"""The forecast's math and clocks: linked hours, ties, waiting cameras, back-to-back sits, long silences, changed setups
and the hours around both clock changes. Made-up data; nothing leaves the tests."""
import shutil
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from chforecast import astro, db, fcmodel as M, forecast, selfcheck, weather
from chforecast.config import Settings
from tests.test_forecast_accuracy import demo  # noqa: F401

CT = ZoneInfo("America/Chicago")
POINT = "33.3,-108.5"


def _demo(demo, tmp_path, **kw):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    s = Settings(**{**dict(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False), **kw})
    return db.connect(tmp_path / "forecast.db"), s


# ------------------------------------------------------------------ chances stay chances
def test_a_sit_is_never_over_100_percent():
    assert M.sit_p(0.2, 0.9, 1.5) == 1.0                                  # was 1.28
    g = np.linspace(0, 1, 21)
    for k in (0.5, 1.0, 1.5):
        a, b = np.meshgrid(g, g)
        p = M.sit_p(a, b, k)
        assert (p >= a - 1e-12).all() and (p <= 1).all()                  # at least hour one's chance, at most certain
    hs = [datetime(2026, 11, 3, 6), datetime(2026, 11, 3, 7)]
    assert forecast.sit_chances(hs, [0.2, 0.9], [True, True], k=1.5) == [(1.0, 0)]
    for k in (0.5, 0.8, 1.5):                                             # the forecast and the check: one formula
        assert forecast.sit_chances(hs, [0.3, 0.8], [True, True], k=k)[0][0] == pytest.approx(float(M.sit_p(0.3, 0.8, k)))


# ------------------------------------------------------------------ ranking with ties
def test_auc_counts_ties_half_whatever_the_order():
    for y in ([0, 0, 1, 1], [1, 1, 0, 0], [0, 1, 0, 1]):
        assert selfcheck.auc(np.full(4, 0.3), np.array(y, float)) == 0.5
    assert selfcheck.auc(np.array([.1, .2, .3, .4]), np.array([0., 0, 1, 1])) == 1.0
    assert selfcheck.auc(np.array([.1, .2]), np.array([1., 1])) is None
    rng = np.random.default_rng(3)
    p, y = rng.integers(0, 6, 300) / 10, (rng.random(300) < 0.3).astype(float)
    hi, lo = p[y == 1][:, None], p[y == 0][None, :]
    assert selfcheck.auc(p, y) == pytest.approx(float(((hi > lo) + 0.5 * (hi == lo)).mean()))     # its definition


# ------------------------------------------------------------------ sits back to back
def test_back_to_back_sits_are_both_listed():
    hs = [datetime(2026, 11, 3, h) for h in range(7, 11)]
    got = [w["start"][11:13] for w in forecast.windows(hs, [.5, .5, .4, .4], [True] * 4)]
    assert got == ["07", "09"]
    hs = [datetime(2026, 11, 3, h) for h in range(5, 18)]
    p = np.random.default_rng(1).random(13)
    at = sorted(int(w["start"][11:13]) for w in forecast.windows(hs, p, [True] * 13, top=99))
    assert all(b - a >= 2 for a, b in zip(at, at[1:]))                    # never an hour in two of them


# ------------------------------------------------------------------ a long silence is unknown
@pytest.mark.parametrize("hours,on", [(24, 25), (72, 73), (73, 2), (96, 2), (120, 2), (144, 2), (500, 2)])
def test_a_silence_over_72_hours_counts_only_the_photos_own_hours(hours, on):
    t = datetime(2026, 9, 20, 6)
    assert len(M.active_hours([t, t + timedelta(hours=hours)])) == on     # 96 h was 51 hours in the middle of it


# ------------------------------------------------------------------ a waiting camera's later hours change nothing
def _two_cams(tmp_path, later: bool):
    """A busy camera, then (later) a sparse one that goes on for 12 days after its last photo, with visits every hour."""
    con = db.init(tmp_path / f"{later}.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False)
    rng, t0, n = np.random.default_rng(5), datetime(2026, 9, 1), [0]

    def photo(cam, t, deer):
        n[0] += 1
        con.execute("INSERT INTO photos (photo_id, path, size, status, camera, cam_time, ts, ir, persons, queued_at) "
                    "VALUES (?, ?, 1, 'done', ?, ?, ?, 0, 0, ?)", (n[0], f"{cam}/{n[0]}.jpg", cam, t.isoformat(), t.isoformat(),
                                                                t.isoformat()))
        if deer:
            con.execute("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, light, moon, id_source) "
                        "VALUES (?, ?, ?, 'doe', 1, 0.9, 0.9, 'Day', 'New', 'model')", (n[0], t.isoformat(), cam))
    with con:
        for c in ("busy", "cell"):
            con.execute("INSERT INTO cameras (camera, name, property_id, created_at) VALUES (?, ?, 1, '2026-09-01T00:00:00')", (c, c))
        for h in range(24 * 40):
            photo("busy", t0 + timedelta(hours=h, minutes=5), rng.random() < 0.25)
        if later:
            for h in range(24 * 40 + 80, 24 * 52):
                photo("cell", t0 + timedelta(hours=h, minutes=5), h % 2 == 0)
    return con, s


def test_hours_after_a_waiting_cameras_last_photo_change_nothing_that_is_learned(tmp_path, monkeypatch):
    seen = []
    real_fit, real_k = M.fit, M.sit_k
    monkeypatch.setattr(M, "fit", lambda X, y, *a, **k: seen.append((np.asarray(X).shape, float(np.sum(y)))) or real_fit(X, y, *a, **k))
    out = {}
    for later in (False, True):
        con, s = _two_cams(tmp_path, later)
        monkeypatch.setattr(M, "sit_k", lambda *a: out.setdefault(later, real_k(*a)))
        f = forecast.build(con, s)
        assert bool(f["fit_through"]) is later and bool(f["fit_hours_left_out"]) is later
        out[later, "a"] = {k: f["animals"]["deer_all"][k] for k in ("n_visits", "usual", "usual_sit", "sit_k", "effects")}
    assert out[False] == out[True]                                         # the linked hours (k and its pairs)
    assert out[False, "a"] == out[True, "a"]
    assert seen and seen[:len(seen) // 2] == seen[len(seen) // 2:]         # each fit saw the same rows both times


def test_too_few_visits_before_the_cutoff_is_too_few(tmp_path):
    con, s = _two_cams(tmp_path, True)
    with con:
        con.execute("DELETE FROM sightings WHERE camera = 'busy'")
    f = forecast.build(con, s)                                             # plenty of visits, all of them after it
    assert "deer_all" not in f["animals"] and f["skipped"]["deer_all"]["reason"] == "few_visits"


# ------------------------------------------------------------------ a changed setup drops the old calibration
def test_a_changed_setup_doesnt_use_the_old_calibration(demo, tmp_path):  # noqa: F811
    con, s = _demo(demo, tmp_path)
    m = selfcheck.load(con)
    g = m["groups"]["deer_all"]
    g.update(show_pct=True, cal={"a": 1.0, "b": 0.5}, ratio_power=0.7)
    m["setup"] = selfcheck.setup_mark(con, s)
    selfcheck.save(con, m)
    a = forecast.build(con, s)["animals"]["deer_all"]
    assert a["show_pct"] and a["calibrated"] and a["ratio_power"] == 0.7
    changes = ("UPDATE cameras SET offset_hours = 1", "UPDATE cameras SET clock = 'always_std'",
               "UPDATE properties SET lat = 36.07, lon = -84.87",
               "UPDATE feeders SET enabled = 1, since = '2026-10-01'",
               "INSERT INTO refills (property_id, ts, camera, kind) SELECT property_id, '2026-12-01T10:00:00', camera, 'removed' "
               "FROM cameras LIMIT 1")
    for sql in changes:
        con.execute(sql)
        assert selfcheck.due(con, s=s), sql
        a = forecast.build(con, s)["animals"]["deer_all"]
        assert not a["show_pct"] and not a["calibrated"] and a["ratio_power"] == 1.0 and not a["show_range"], sql
        assert a["pct_reason"] == "checking" and all(w["pct"] is None for w in a["windows"]), sql
        con.rollback()
    assert forecast.build(con, s)["animals"]["deer_all"]["show_pct"]       # put back: the check fits again


# ------------------------------------------------------------------ camera clocks that never change
@pytest.mark.parametrize("zone", ["America/Chicago", "America/Denver", "America/St_Johns", "America/Phoenix",
                                  "Australia/Sydney", "Europe/Dublin"])
def test_a_clock_that_never_changes_is_right_every_hour_of_the_year(zone):
    z = ZoneInfo(zone)
    winter = min(datetime(2026, m, 1, tzinfo=z).utcoffset() for m in (1, 7))
    for clock, off in (("always_dst", winter + timedelta(hours=1)), ("always_std", winter)):
        for h in range(365 * 24):
            t = datetime(2026, 1, 1, 0, 30) + timedelta(hours=h)
            want = t.replace(tzinfo=timezone(off)).astimezone(z)
            assert astro.corrected_time(t, clock, 0, z) == want.replace(tzinfo=None), (clock, t)


def test_the_hours_around_both_clock_changes():
    def c(*t):
        return astro.corrected_time(datetime(*t), "always_dst", 0, CT)
    assert c(2026, 11, 1, 2, 30) == datetime(2026, 11, 1, 1, 30)          # was 2:30
    assert c(2026, 3, 8, 3, 30) == datetime(2026, 3, 8, 3, 30)            # was 2:30, a time that day doesn't have


def test_an_upgrade_works_out_only_cameras_with_a_photo_in_those_hours(service):
    from chforecast import service as S
    with service.writer() as con:
        service.settings.tz = "America/Chicago"
        for cam, clock, stamp, ts in (("hit", "always_dst", "2026-11-01T02:30:00", "2026-11-01T02:30:00"),
                                      ("fine", "always_dst", "2026-12-01T07:00:00", "2026-12-01T06:00:00"),
                                      ("local", "local", "2026-11-01T02:30:00", "2026-11-01T02:30:00")):
            con.execute("INSERT INTO cameras (camera, name, property_id, clock, created_at) VALUES (?, ?, 1, ?, 'x')", (cam, cam, clock))
            con.execute("INSERT INTO photos (path, size, status, camera, cam_time, ts, queued_at) VALUES (?, 1, 'done', ?, ?, ?, 'x')",
                        (cam + "/a.jpg", cam, stamp, ts))
    service._retime_clock_changes(service.reader())
    import json
    assert set(json.loads(db.get_meta(service.reader(), S.RETIME_META))) == {"hit"}
    service.retime_soon()
    assert service._retime(service.reader())
    assert service.reader().execute("SELECT ts FROM photos WHERE camera = 'hit'").fetchone()[0] == "2026-11-01T01:30:00"
    service._retime_clock_changes(service.reader())                       # once only
    assert json.loads(db.get_meta(service.reader(), S.RETIME_META)) == {}


# ------------------------------------------------------------------ weather hours
def _utc_weather(asked):
    """A made-up service whose temperature is the UTC hour, plus 100 per day of the year."""
    def get(url, q):
        asked.append(q)
        assert q["timezone"] == "GMT"
        a = datetime.fromisoformat(q["start_date"]) if "start_date" in q else datetime(2026, 10, 31)
        b = datetime.fromisoformat(q["end_date"]) if "end_date" in q else datetime(2026, 11, 5)
        ts = [a + timedelta(hours=i) for i in range(int((b - a).total_seconds() // 3600) + 24)]
        return {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in ts],
                **{k: [float(t.hour + 100 * t.timetuple().tm_yday) for t in ts] for k in {*weather.REC_VARS, *weather.FC_VARS}}}
    return get


def _true(t, zone):
    u = t.replace(tzinfo=zone).astimezone(timezone.utc)
    return float(u.hour + 100 * u.timetuple().tm_yday)


def test_each_stored_hour_has_its_own_weather_on_both_sides_of_a_clock_change(tmp_path, monkeypatch):
    con = db.init(tmp_path / "x.db")
    s = Settings(data_dir=tmp_path, tz="America/Chicago", weather_enabled=True)
    asked = []
    monkeypatch.setattr(weather, "_get", _utc_weather(asked))
    assert weather.update_recorded(con, s, POINT, date(2026, 10, 30), date(2026, 11, 3))
    got = weather.recorded(con, POINT)
    assert len(got) == 5 * 24 and min(got) == datetime(2026, 10, 30) and max(got) == datetime(2026, 11, 3, 23)
    assert all(w["temp_f"] == _true(t, CT) for t, w in got.items())
    weather.update_forecast(con, s, POINT)
    fc = weather.forecast(con, POINT)
    assert fc and all(w["temp_f"] == _true(t, CT) for t, w in fc.items())


def test_a_zone_half_an_hour_off_still_gets_every_clock_hour(tmp_path, monkeypatch):
    con = db.init(tmp_path / "x.db")
    s = Settings(data_dir=tmp_path, tz="America/St_Johns", weather_enabled=True)
    monkeypatch.setattr(weather, "_get", _utc_weather([]))
    assert weather.update_recorded(con, s, POINT, date(2026, 10, 10), date(2026, 10, 11))
    assert sorted(weather.recorded(con, POINT)) == [datetime(2026, 10, 10) + timedelta(hours=h) for h in range(48)]


def test_weather_stored_by_an_older_version_is_fetched_again_once_and_kept_if_that_fails(tmp_path, monkeypatch):
    con = db.init(tmp_path / "x.db")
    s = Settings(data_dir=tmp_path, tz="America/Chicago", weather_enabled=True)
    d = date(2026, 10, 10)
    with con:
        for h in range(24):
            con.execute("INSERT INTO weather_hourly (point, ts, temp_f, final) VALUES (?, ?, -1, 1)", (POINT, f"{d}T{h:02d}:00"))
    before = selfcheck.setup_mark(con, s)

    def down(url, q):
        raise OSError("made-up outage")
    monkeypatch.setattr(weather, "_get", down)
    assert weather.update_recorded(con, s, POINT, d, d) is False
    assert len(weather.recorded(con, POINT)) == 24 and selfcheck.setup_mark(con, s) == before       # the old hours stay
    asked = []
    monkeypatch.setattr(weather, "_get", _utc_weather(asked))
    assert weather.update_recorded(con, s, POINT, d, d) and len(asked) == 1
    assert all(w["temp_f"] == _true(t, CT) for t, w in weather.recorded(con, POINT).items())
    assert selfcheck.setup_mark(con, s) != before                          # the check runs again on the right hours
    assert weather.update_recorded(con, s, POINT, d, d) and len(asked) == 1      # and never again
