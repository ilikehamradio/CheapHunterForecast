"""The roadmap's model work: facts without steps (sun, season, rut), each factor tried by itself, changes at the cameras, the
weather as it was forecast then, drift, and the hour-by-hour chances with their ranges."""
import json
import math
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from chforecast import clock, db, events, fcmodel as M, forecast, hourly, issued, places, reroot, selfcheck, weather
from chforecast.config import Settings

ZONE = ZoneInfo("America/Denver")
START = datetime(2026, 9, 1)
PL = SimpleNamespace(property_id=1, name="Farm", lat=40.0, lon=-105.0, has_location=True, point="40.0,-105.0", rut_peak="")
GAP = timedelta(minutes=10)


def prop(days=84, dates=None, **kw):
    act = [START + timedelta(hours=i) for i in range(24 * days)]
    rng = np.random.default_rng(3)
    rec = {h: {"temp_f": 50 + 10 * math.sin(h.hour / 4), "wind_mph": float(rng.choice([2, 7, 12, 20])), "precip_in": 0.0, "pressure_hpa": 1015 + 10 * math.sin(i / 30),
               "cloud_pct": float(rng.integers(0, 101))} for i, h in enumerate(act)}
    p = M.Prop(PL, ["a"], act, dict.fromkeys(act, 1), rec, {}, [], [], None, 1)
    p.dates = dates or {"rut": None, "opener": None}
    p.gear = {h: ["a#0"] for h in act}
    for k, v in kw.items():
        setattr(p, k, v)
    p.rows = [M.attrs(p, h, ZONE, p.dates) for h in act]
    p.shoot = [7 <= h.hour < 18 for h in act]
    return p


def flat_of(p, chance, seed=1):
    rng = np.random.default_rng(seed)
    got = [(h + timedelta(minutes=20), "a", "doe") for h, r in zip(p.act, p.rows) if rng.random() < chance(h, r)]
    p.csight, p.sightings = got, [(t, lab) for t, _, lab in got]
    return selfcheck.flatten([p], {"deer_all": ("Deer", ("doe",))}, GAP)


def trial(flat, base=M.DEFAULT, dated=False):
    cuts, cache = selfcheck.folds(flat[0]), {}
    run = lambda c: selfcheck.evaluate(flat, "deer_all", c, cuts, 12, cal_mode="shrunk", full=False, cache=cache)
    facs, cfg = selfcheck.factors(flat, "deer_all", base, run(base), run, dated)
    return {x["key"]: x for x in facs}, cfg


# ------------------------------------------------------------------ facts without steps
def test_the_suns_clock_follows_the_season_and_has_no_steps():
    from chforecast import astro
    for d in (date(2026, 9, 10), date(2026, 12, 20)):
        rise, sset = astro.sun_times(d, PL.lat, PL.lon, ZONE)
        h = rise.replace(minute=0, second=0)
        x = M.sun_shares(h, PL, ZONE)
        assert sum(x.values()) == pytest.approx(1) and set(x) <= set(M.SUN) and max(x, key=x.get) in ("rise-1", "rise+0", "rise+1")
        assert max(M.sun_shares(sset.replace(minute=0, second=0), PL, ZONE).items(), key=lambda q: q[1])[0].startswith("set")
    assert M.sun_shares(START, SimpleNamespace(has_location=False), ZONE) is None


def test_season_and_rut_curves_change_a_little_each_day():
    for f in (M.season_shares, lambda d: M.rut_shares(d, (11, 14))):
        last = None
        for i in range(200):
            x = f(date(2026, 8, 1) + timedelta(days=i))
            assert not x or sum(x.values()) == pytest.approx(1)
            if last is not None and x and last:
                assert sum(abs(x.get(k, 0) - last.get(k, 0)) for k in {*x, *last}) < 0.2, (i, x, last)
            last = x
    assert M.rut_shares(date(2026, 11, 14), (11, 14)) == {"+0": 1.0} and M.rut_shares(date(2026, 7, 1), (11, 14)) == {}
    assert M.rut_shares(date(2026, 11, 14), None) is None


def test_every_weather_measure_is_its_own_fact_and_unknown_weather_is_none():
    p = prop(10)
    r = p.rows[50]
    assert r["wind"] in ("calm", "light", "breezy", "windy") and r["rain"] == "dry" and r["front"] in ("falling", "steady", "rising")
    p.rec = {}
    x = M.weather_facts(p, p.act[50], {})
    assert set(x) == {"temp", "tanom", "wind", "rain", "cloud", "pressure", "front"} and not any(x.values())
    cols = M.columns(dict(M.DEFAULT, feats=["wind", "sun", "gear"]), {1}, p.rows)
    assert ("gear", "a#0") in cols and np.isfinite(M.encode(p.rows, cols)).all()


# ------------------------------------------------------------------ each factor has to earn its place
def test_a_real_effect_is_found_and_what_does_nothing_is_left_out():
    p = prop(98)
    facs, cfg = trial(flat_of(p, lambda h, r: 0.45 if r["wind"] == "calm" else 0.08))
    assert facs["wind"]["verdict"] == "helps" and facs["wind"]["change_pct"] < -5 and "wind" in cfg["feats"]
    assert facs["wind"]["better_weeks"] > facs["wind"]["weeks"] / 2
    for k in ("moon", "moonpos", "rain", "cloud"):
        assert facs[k]["verdict"] != "helps" and not facs[k]["in_use"] and k not in cfg["feats"]
    assert facs["rutcurve"]["verdict"] == "no_data" and facs["feeder"]["verdict"] == "no_data" and facs["gear"]["verdict"] == "no_data"


def test_the_moon_counts_where_it_really_does():
    facs, cfg = trial(flat_of(prop(98), lambda h, r: 0.5 if r["moonpos"] == "Overhead" else 0.08))
    assert facs["moonpos"]["verdict"] == "helps" and "moonpos" in cfg["feats"]


def test_noise_rarely_gets_anything_in():
    got = 0
    for seed in range(4):
        facs, _ = trial(flat_of(prop(84), lambda h, r: 0.18, seed))
        got += sum(x["verdict"] == "helps" for x in facs.values())
    assert got <= 0.1 * 4 * len(M.FACTORS)


def test_a_rut_curve_is_learned_before_the_peak_and_needs_the_date():
    dates = {"rut": (11, 10), "opener": None}
    p = prop(110, dates)
    chance = lambda h, r: 0.06 + 0.4 * math.exp(-((M.days_from(h.date(), (11, 10))) / 12) ** 2)
    facs, _ = trial(flat_of(p, chance), dict(M.DEFAULT, half_life_days=None), True)
    assert facs["rutcurve"]["verdict"] in ("helps", "unclear") and facs["rutcurve"]["change_pct"] < 0


# ------------------------------------------------------------------ one visit past several cameras
def test_a_deer_walking_from_one_camera_to_the_next_is_one_visit():
    t = START
    s = [(t, "a", "doe"), (t + timedelta(minutes=14), "b", "doe"), (t + timedelta(minutes=60), "b", "doe")]
    near, far = {"a": (40.0, -105.0), "b": (40.0015, -105.0)}, {"a": (40.0, -105.0), "b": (40.1, -105.0)}
    assert len(M.visit_runs(s, {"doe"}, GAP, near)) == 2 and M.visit_runs(s, {"doe"}, GAP, near)[0][2] == ["a", "b"]
    assert len(M.visit_runs(s[:1] + [(t + timedelta(minutes=29), "b", "doe")], {"doe"}, GAP, far)) == 1     # never longer than ACROSS_MAX
    assert len(M.visit_runs(s[:1] + [(t + timedelta(minutes=31), "b", "doe")], {"doe"}, GAP, far)) == 2
    # the same camera: the gap alone, as before; and another animal isn't in it
    assert len(M.visit_runs([(t, "a", "doe"), (t + timedelta(minutes=14), "a", "doe")], {"doe"}, GAP, near)) == 2
    assert len(M.visit_runs([(t, "a", "doe"), (t + timedelta(minutes=5), "b", "raccoon")], {"doe"}, GAP, near)) == 1


def test_one_that_stays_counts_in_every_hour_it_was_there():
    p = prop(2)
    p.csight = [(START + timedelta(minutes=m), "a", "doe") for m in range(50, 130, 8)]
    p.sightings = [(t, lab) for t, _, lab in p.csight]
    _, _, _, _, Y, _ = selfcheck.flatten([p], {"d": ("Doe", ("doe",))}, GAP)
    assert Y["d"].sum() == 1 and Y["d" + selfcheck.SEEN].sum() == 3


# ------------------------------------------------------------------ changes at the cameras
def test_hours_from_before_a_change_count_less_and_only_once_it_happened():
    p = prop(40)
    p.changes = [(START + timedelta(days=20), "moved")]
    cfg = dict(M.DEFAULT, half_life_days=None, before=0.25)
    w = M.weights(p.act, [1] * len(p.act), {1: p}, p.act[-1], cfg)
    assert set(w[:480]) == {0.25} and set(w[480:]) == {1.0}
    assert set(M.weights(p.act[:240], [1] * 240, {1: p}, START + timedelta(days=10), cfg)) == {1.0}
    assert M.config_key(cfg) != M.config_key(M.DEFAULT) and M.weights(p.act, [1] * len(p.act), {1: p}, p.act[-1], dict(cfg, before=None)) is None


def test_the_feeders_hours():
    p = prop(1, feed=[(datetime.min, False, frozenset()), (START + timedelta(days=1), True, frozenset({"06"})), (START + timedelta(days=30), False, frozenset({"06"}))])
    at = lambda d, h: M.feeder_shares(p, START + timedelta(days=d, hours=h))
    assert at(0, 6) == {} and at(31, 6) == {}
    assert set(at(2, 6)) == set(M.FEEDER) and set(at(2, 7)) == set(M.FEEDER) and set(at(2, 12)) == {"feeder on", "feeder's first 2 weeks"}
    assert set(at(20, 12)) == {"feeder on"}
    p.cams = []
    assert [k for _, k in M.changes_of(p, {}, {}, START)] == ["feeder_on", "feeder_off"]


def test_drift_needs_three_weeks_the_same_way():
    def fl(said, seen):
        y, out, n = [], [], 0
        for a, b in zip(said, seen):
            k = 168
            y += [1.0] * round(b * k) + [0.0] * (k - round(b * k))
            out.append({"te": np.arange(n, n + k), "pc": np.full(k, a)})
            n += k
        return out, np.array(y)
    assert selfcheck.drift_check(*fl([.2] * 5, [.2, .2, .05, .05, .05]))["state"] == "drifting"
    assert selfcheck.drift_check(*fl([.2] * 5, [.2, .2, .05, .3, .05]))["state"] == "steady"
    assert selfcheck.drift_check(*fl([.2] * 2, [.2, .2]))["state"] == "unknown"
    assert "Fewer came" in selfcheck.drift_check(*fl([.2] * 3, [.05] * 3))["text"] and "More came" in selfcheck.drift_check(*fl([.1] * 3, [.4] * 3))["text"]


# ------------------------------------------------------------------ the weather as it was forecast then
def test_past_weeks_use_the_weather_forecast_there_was(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    now = datetime(2026, 10, 1)
    with con:
        con.executemany("INSERT INTO weather_forecast (point, ts, temp_f, precip_in, pressure_hpa, cloud_pct, wind_mph, fetched_at) VALUES ('1,1', ?, 30, 0, 1000, 90, 25, 'x')",
                        [((now + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M"),) for i in range(24 * 12)])
        weather.keep_issued(con, "1,1", now.date())
        weather.keep_issued(con, "1,1", now.date())
        weather.keep_issued(con, None, now.date())
        con.execute("INSERT INTO weather_issued VALUES ('1,1', '2026-09-30', 'junk'), ('1,1', 'soon', '[]')")
    kept = weather.issued(con, "1,1")
    assert list(kept) == [now.date()] and len(kept[now.date()]) == 24 * 8
    p = prop(60, wxi=kept)
    cut, h = now + timedelta(days=1), now + timedelta(days=3)
    row = p.rows[p.act.index(h)]
    assert M.as_forecast(row, p, h, False, cut)["wind"] == "windy" and M.as_forecast(row, p, h, False, cut)["cloud"] == "cloudy"
    assert M.as_forecast(row, p, h, False, now)["wind"] == row["wind"]                      # nothing was kept by then
    flat = flat_of(p, lambda h, r: 0.3)
    fl = selfcheck.backtest(flat, "deer_all", M.DEFAULT, [cut], 12)
    got = selfcheck.weather_tested(flat, fl)
    assert got["as_forecast_hours"] > 100 and sum(got.values()) == len(fl[0]["te"])


# ------------------------------------------------------------------ hour by hour
def test_ranges_hold_about_as_often_as_they_say():
    held = of = 0
    for seed in range(6):
        rng = np.random.default_rng(seed)
        week = np.exp(rng.normal(0, 0.4, 20))                     # weeks really differ
        p = prop(112)
        flat = flat_of(p, lambda h, r: min(0.9, (0.25 if h.hour in (6, 7, 17, 18) else 0.12) * week[(h - START).days // 7]), seed)
        g = "deer_all" + selfcheck.SEEN
        e = selfcheck.evaluate(flat, g, M.SIMPLE, selfcheck.folds(flat[0]), 12, cal_mode="shrunk", full=False)
        c = hourly.check(flat, g, e["fl"])
        held, of = held + c["held"], of + c["of"]
        assert c["source"] in ("model", "history") and 0.1 < c["sd"] < 1
    assert 0.7 <= held / of <= 0.97


def test_the_hours_card_from_history_and_too_little_of_it():
    p = prop(30)
    flat_of(p, lambda h, r: 0.6 if h.hour in (6, 7, 8) else 0.03)
    seen, future = M.seen_hours(p, ("doe",)), [p.act[-1] + timedelta(hours=i + 1) for i in range(48)]
    x = hourly.build(p, seen, future, None, None)
    at = {h["ts"][11:13]: h for h in x["hours"]}
    assert x["source"] == "history" and at["07"]["pct"] > 35 > 12 > at["13"]["pct"] and at["07"]["usual"] > at["13"]["usual"]
    assert all(0 <= h["low"] <= h["pct"] <= h["high"] <= 100 for h in x["hours"]) and x["held"] is None
    wide = hourly.build(p, seen, future, None, {"source": "history", "sd": 1.0, "held": 8, "of": 10})
    assert all(a["low"] <= b["low"] and a["high"] >= b["high"] for a, b in zip(wide["hours"], x["hours"]))
    m = hourly.build(p, seen, future, np.full(48, 0.33), {"source": "model", "sd": 0.4, "held": 8, "of": 10})
    assert m["source"] == "model" and {h["pct"] for h in m["hours"]} == {33}
    assert hourly.build(p, set(), future, None, None) is None and hourly.build(prop(2), seen, future, None, None) is None


def test_confidence_is_limited_after_a_change_and_good_only_when_earned():
    h = {"source": "history", "usual_days": 60, "held": {"held": 40, "of": 48}}
    gm = {"hourly": {"source": "history", "skill": {"weeks": 8, "low": 0.02}}, "honest": {"low": 0.02}, "drift": {"state": "steady"}}
    assert hourly.confidence(gm, h, False, 0.5, False)[0] == "good" and hourly.confidence(gm, h, True, 0.5, False)[0] == "limited"
    assert hourly.confidence({**gm, "hourly": {"source": "history", "skill": {"weeks": 8, "low": -0.02}}}, h, False, 0.5, False)[0] == "fair"
    for bad in (({}, h, False, 0.5, False), (gm, {**h, "usual_days": 9}, False, 0.5, False), (gm, h, False, 9, False), (gm, h, False, 0.5, True),
                ({**gm, "drift": {"state": "drifting", "text": "Fewer came."}}, h, False, 0.5, False)):
        level, why = hourly.confidence(*bad)
        assert level == "limited" and why


# ------------------------------------------------------------------ what was logged, and share keys
def seeded(tmp_path, monkeypatch, days=40, now=datetime(2026, 10, 11, 9)):
    monkeypatch.setattr(clock, "now", lambda zone=None: now.replace(tzinfo=ZONE).astimezone(zone) if zone else now)
    con = db.init(tmp_path / "forecast.db")
    rng = np.random.default_rng(5)
    with con:
        for c in ("a", "b"):
            con.execute("INSERT INTO cameras (camera, property_id, name, created_at) VALUES (?, 1, ?, '')", (c, c.upper()))
        for i in range(days * 24):
            t = START + timedelta(hours=i, minutes=int(rng.integers(0, 60)))
            if t < now:
                pid = con.execute("INSERT INTO photos (queued_at, path, size, status, camera, ts, processed_at) VALUES ('', ?, 1, 'done', 'a', ?, ?)",
                                  (f"a/{i}.jpg", t.strftime(forecast.ISO), (t + timedelta(minutes=5)).strftime(forecast.ISO))).lastrowid
                if rng.random() < 0.2:
                    con.execute("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, light, moon) VALUES (?, ?, 'a', 'doe', 1, 1, 1, 'model', 'Day', 'New')",
                                (pid, t.strftime(forecast.ISO)))
    return con, Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False), now


def log(con, cam, t, kind):
    with con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, ?, ?)", (t.strftime(forecast.ISO), cam, kind))


def test_the_forecast_says_its_recalibrating_and_a_share_key_never_learns_when_someone_was_there(tmp_path, monkeypatch):
    con, s, now = seeded(tmp_path, monkeypatch)
    assert forecast.build(con, s)["recalibrating"] is None
    log(con, "a", now - timedelta(days=3), "moved")
    selfcheck.save(con, selfcheck.run(con, s))
    f = forecast.build(con, s)
    r = f["recalibrating"]
    assert r["kind"] == "moved" and r["days_needed"] == 14 and 3 <= r["days_in"] <= 4 and "recalibrated" in r["text"]
    assert f["freshness"][0]["running"] == 1 and "awaiting" in f["event_kinds"] and "moved" in f["setup_changed"]["text"]
    g = json.dumps(forecast.for_guest(json.loads(json.dumps(f))))
    assert "moved" not in g and "recalibrat" not in g and "freshness" not in g and "Something changed" not in g


def test_a_camera_nobody_logged_counts_as_a_change(tmp_path, monkeypatch):
    con, s, now = seeded(tmp_path, monkeypatch)
    with con:
        con.execute("INSERT INTO photos (queued_at, path, size, status, camera, ts, processed_at) VALUES ('', 'b/1.jpg', 1, 'done', 'b', ?, '')", ((now - timedelta(days=5)).strftime(forecast.ISO),))
    assert forecast.build(con, s)["recalibrating"]["kind"] == "new_camera"


def test_running_again_brings_the_wait_for_its_photos_back(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    with con:
        con.execute("INSERT INTO cameras (camera, property_id, name, created_at) VALUES ('a', 1, 'A', '')")
    last = {"a": START}
    log(con, "a", START + timedelta(hours=5), "off")
    assert M.taken_down(con, {}, last) == {"a": "stopped"}
    log(con, "a", START + timedelta(hours=6), "on")
    assert M.taken_down(con, {}, last) == {}
    log(con, "a", START + timedelta(hours=30), "removed")
    assert M.taken_down(con, {}, last) == {"a": "taken_down"}
    # stopped, but it took photos for days after: it was running
    assert M.taken_down(con, {}, {"a": START + timedelta(hours=65)}) != {"a": "stopped"}


def test_an_awaited_card_holds_the_hours_after_its_last_photo_back(tmp_path, monkeypatch):
    con, s, now = seeded(tmp_path, monkeypatch)
    with con:
        for i in range(0, 200, 3):
            t = START + timedelta(hours=i)
            con.execute("INSERT INTO photos (queued_at, path, size, status, camera, ts, processed_at) VALUES ('', ?, 1, 'done', 'b', ?, '')", (f"b/{i}.jpg", t.strftime(forecast.ISO)))
    assert M.gather(con, s, {"a", "b"})[0].until is None
    log(con, "b", START + timedelta(hours=220), "awaiting")
    assert M.gather(con, s, {"a", "b"})[0].until == START + timedelta(hours=198)


def test_photos_that_come_days_late_are_noticed(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    with con:
        for c, late in (("a", 0.1), ("b", 60)):
            con.execute("INSERT INTO cameras (camera, property_id, name, created_at) VALUES (?, 1, ?, '')", (c, c))
            for i in range(40):
                t = START + timedelta(hours=6 * i)
                con.execute("INSERT INTO photos (queued_at, path, size, status, camera, ts, processed_at) VALUES ('', ?, 1, 'done', ?, ?, ?)",
                            (f"{c}/{i}.jpg", c, t.strftime(forecast.ISO), (t + timedelta(hours=late)).strftime(forecast.ISO)))
    assert M.late_cameras(con, ["a", "b"], ZONE) == {"b"}


def test_junk_kept_forecasts_are_skipped(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    p = prop(3)
    with con:
        con.executemany("INSERT INTO issued (property_id, animal, date, made_at, model, day_pct, hours) VALUES (1, 'd', ?, '', '', ?, ?)",
                        [("2026-09-01", "junk", "[[9, 0.2]]"), ("2026-09-02", 50, "[[Infinity, 0.2]]"), ("2026-09-03", 40, "[[9, 0.5], [10, 0.5]]")])
    got = issued.score(con, [p], {"d": ("Doe", ("doe",))}, lambda b, labs: {START + timedelta(days=2, hours=9)}, lambda b, labs: {})
    assert got["d"]["days"] == 1 and got["d"]["weekly"] == [{"start": "2026-08-31", "said": 0.5, "seen": 0.5, "hours": 2}]


def test_the_stored_check_is_plain_json_and_the_second_one_reuses_the_factors(tmp_path, monkeypatch):
    con, s, _ = seeded(tmp_path, monkeypatch)
    a = selfcheck.run(con, s)
    selfcheck.save(con, a)
    n, was = [], selfcheck.factors
    monkeypatch.setattr(selfcheck, "factors", lambda *x: n.append(1) or was(*x))
    b = selfcheck.run(con, s)
    assert not n and [x["key"] for x in b["groups"]["deer_all"]["factors"]] == list(M.FACTORS)
    json.dumps(selfcheck.load(con), allow_nan=False)
    selfcheck.save(con, b)
    forecast._store(con, "", forecast.build(con, s))
    r = forecast.check_report(con)["animals"]["deer_all"]
    assert {"factors", "weekly", "drift", "by_camera", "by_spot", "presence", "weather_tested", "issued_weekly", "adapted"} <= set(r)
    assert r["by_camera"][0]["camera"] == "a" and "cal" not in r["presence"]


def test_the_season_log_counts_visits_the_same_way():
    from chforecast import web
    at = lambda m, cam, n: {"photo_id": n, "ts": (START + timedelta(minutes=m)).strftime(forecast.ISO), "camera": cam, "label": "doe", "count": 1, "confidence": 0.9, "score": 0.9,
                            "id_source": "model", "temp_f": None}
    rows = [at(0, "a", 1), at(14, "b", 2), at(60, "b", 3), at(74, "b", 4)]
    mine = M.visit_runs([(db.parse_ts(r["ts"]), r["camera"], r["label"]) for r in rows], {"doe"}, GAP, None)
    log_ = web.group_log(rows, ("doe",), GAP)
    assert [(v[0], v[1], v[3]) for v in log_] == [(a.strftime(forecast.ISO), b.strftime(forecast.ISO), ",".join(sorted(c))) for a, b, c in mine] and len(log_) == 3


def test_a_factor_that_stays_is_never_called_no_help():
    """In the usual setup and not clearly worse: it stays, and the screen says there's no clear difference, not "doesn't help"."""
    y = np.array([0.0, 1.0] * 200)
    T = [datetime(2026, 9, 1) + timedelta(hours=i) for i in range(400)]
    rows = [{"since": i % 5} for i in range(400)]
    fold = lambda e: {"fl": [{"te": np.arange(w * 100, w * 100 + 100), "pc": np.full(100, 0.5 + e)} for w in range(4)]}
    flat = (T, [1] * 400, rows, [True] * 400, {"g": y}, {})
    base = {"feats": ["block", "since"], "half_life_days": 28, "c": 0.5}
    got, _ = selfcheck.factors(flat, "g", base, fold(0.01), lambda cfg: fold(0.0), True)
    x = next(f for f in got if f["key"] == "since")
    assert x["in_use"] and x["change_pct"] > 0 and x["verdict"] == "unclear" and "No clear difference" in x["text"]


def test_a_guest_is_not_told_that_or_when_something_changed_at_the_cameras():
    def card():
        return {"hourly": {"source": "model", "source_text": "x", "changed": True, "current_days": 3, "usual_days": 90, "confidence": "limited",
                           "confidence_why": ["A camera was moved."], "days": []}}
    f = {"animals": {"deer_all": card()}, "properties": [{"property_id": 1, "animals": {"deer_all": card()}, "notes": []}], "setup_changed": {"date": "x"},
         "recalibrating": {}, "freshness": [], "event_kinds": [], "_guest": {"owner words": "guest words"}}
    f["animals"]["deer_all"]["hourly_note"] = f["properties"][0]["animals"]["deer_all"]["hourly_note"] = "owner words"
    got = forecast.guest_words(f)
    for a in (got["animals"]["deer_all"], got["properties"][0]["animals"]["deer_all"]):
        assert not {"changed", "current_days"} & set(a["hourly"]) and a["hourly"]["confidence_why"] == [] and a["hourly"]["usual_days"] == 90
        assert a["hourly_note"] == "guest words"
    assert not {"setup_changed", "recalibrating", "freshness", "event_kinds"} & set(got)


# ------------------------------------------------------------------ a replayed week knows nothing from after its start
def test_recorded_weather_after_the_cutoff_says_nothing_in_a_replayed_week():
    p = prop(40)
    cut = START + timedelta(days=30)
    p.wxi = {cut.date() - timedelta(days=1): {cut + timedelta(hours=i): {"temp_f": 50.0, "pressure_hpa": 1015.0} for i in range(24 * 7)}}
    h = cut + timedelta(days=5, hours=9)
    row = p.rows[p.act.index(h)]
    was = M.as_forecast(row, p, h, True, cut)
    p.rec = {t: (dict(w, temp_f=w["temp_f"] + 40, pressure_hpa=990) if t >= cut else w) for t, w in p.rec.items()}
    assert M.as_forecast(row, p, h, True, cut) == was and was["tanom"] is not None


def test_a_camera_put_up_after_the_cutoff_is_not_in_a_replayed_week():
    p = prop(40)
    cut = START + timedelta(days=30)
    p.gear = {h: ["a#0"] + (["b#0"] if h >= cut + timedelta(days=2) else []) for h in p.act}
    p.gear_hours = sorted(p.gear)
    h = cut + timedelta(days=4)
    assert set(M.as_forecast({"gear": {"a#0": 1.0, "b#0": 1.0}}, p, h, True, cut)["gear"]) == {"a#0"}
    assert set(M.gear_at(p, cut + timedelta(days=3))) == {"a#0", "b#0"}


def test_a_change_needs_most_weeks_not_only_a_good_average():
    errs = [(1.0, 9.0)] * 3 + [(10.2, 10.0)] * 8
    assert not selfcheck.proven(*selfcheck.week_cut(errs), 11) and selfcheck.proven(*selfcheck.week_cut([(9.0, 10.0)] * 11), 11)


def test_a_camera_is_compared_with_the_visits_that_began_not_every_hour_one_stood_there(tmp_path):
    p = prop(60)
    con = db.init(tmp_path / "x.db")
    days = [START + timedelta(days=d, hours=6, minutes=30) for d in range(60)]
    p.csight = [(t + timedelta(minutes=9 * k), "a", "doe") for t in days for k in range(17)]          # each stays about 2.5 hours
    p.sightings = [(t, lab) for t, _, lab in p.csight]
    flat = selfcheck.flatten([p], {"deer_all": ("Deer", ("doe",))}, GAP)
    te = np.arange(len(p.act))
    fl = [{"te": te, "pc": np.full(len(te), 1 / 24), "base": 1 / 24}]
    [r] = selfcheck.by_camera(con, [p], flat, ("doe",), GAP, fl, "deer_all")["by_camera"]
    assert r["seen"] == r["said"] == round(1 / 24, 4) and r["low"] <= r["seen"] <= r["high"]


# ------------------------------------------------------------------ the feeder off and on again; what makes the check run again
def test_a_feeder_switched_on_again_with_its_old_start_is_on_from_then(tmp_path):
    con = db.init(tmp_path / "x.db")
    with con:
        for at, on in (("2026-09-01T00:00:00", 1), ("2026-10-01T09:00:00", 0), ("2026-11-01T09:00:00", 1)):
            con.execute("INSERT INTO feeder_log (property_id, changed_at, enabled, since, times, seconds) VALUES (1, ?, ?, '2026-09-01', '[\"07:00\"]', 5)", (at, on))
    feed = M.feeder_times(con, {})[1]
    assert [(t.month, on) for t, on, _ in feed] == [(9, True), (10, False), (11, True)]
    assert M.feeder_shares(SimpleNamespace(feed=feed), datetime(2026, 11, 20, 7)) and not M.feeder_shares(SimpleNamespace(feed=feed), datetime(2026, 10, 20, 7))
    assert [(x["kind"], x["date"][5:7]) for x in events.changes(con, set(), {1}, "2026-12-31T00:00:00")] == [("feeder_on", "09"), ("feeder_off", "10"), ("feeder_on", "11")]


def test_the_feeders_times_and_a_camera_moved_on_the_map_run_the_check_again(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False)
    with con:
        con.execute("INSERT INTO cameras (camera, property_id, name, clock, created_at, lat, lon) VALUES ('a', 1, 'A', 'local', '', 40.0, -105.0)")
        con.execute("INSERT OR REPLACE INTO feeders (property_id, enabled, since, times, seconds) VALUES (1, 1, '2026-09-01', '[\"07:00\"]', 5)")
    marks = [selfcheck.setup_mark(con, s)]
    for q in ("UPDATE feeders SET times = '[\"08:00\"]'", "UPDATE cameras SET lat = 40.004"):
        con.execute(q)
        marks.append(selfcheck.setup_mark(con, s))
    assert len(set(marks)) == 3 and selfcheck.setup_mark(con, s) == marks[-1]


def test_seven_properties_on_one_date_do_not_unlock_a_week_of_scores():
    blocks = [SimpleNamespace(pl=SimpleNamespace(property_id=i), act=[START], shoot=[True], until=None) for i in range(7)]
    rows = [dict(property_id=i, animal="deer", date=START.date().isoformat(), hours="[[0,0.3]]", day_pct=None) for i in range(7)]
    result = issued.score(SimpleNamespace(execute=lambda sql: rows), blocks, {"deer": ("", [])},
                          lambda *_: set(), lambda *_: {})["deer"]
    assert result["hours"] == 7 and result["days"] == 1 and not result["enough"]


def test_combination_needs_more_than_one_big_win():
    y = np.zeros(10)
    def trial(pred):
        return {"fl": [{"te": [i], "pc": np.array([v])} for i, v in enumerate(pred)]}
    base = trial([.5] * 10)
    assert not selfcheck.wins_weeks(trial([.01] * 4 + [.51] * 6), base, y)
    assert selfcheck.wins_weeks(trial([.45] * 10), base, y)


def test_selection_only_sees_completed_weeks(monkeypatch):
    y = np.array([0., 1.] * 5)
    flat = (list(range(10)), [1]*10, [{}]*10, [True]*10, {"g": y}, {})
    def trial(cfg, mode=selfcheck.CAL_MODE):
        return {"fl": [{"pc": np.array([.4, .6]), "te": np.array([i, i+1]), "base": .5} for i in range(0, 10, 2)]}
    ends = []
    def choose(past, g, dated, earlier, base, e0):
        ends.append(len(past[4][g]))
        assert len(past[2]) == ends[-1] == 2 * len(earlier(M.RECENT)["fl"])
        return [], base, selfcheck.CAL_MODE, None, None
    monkeypatch.setattr(selfcheck, "select_model", choose)
    assert selfcheck.replay_selection(flat, "g", False, trial)["weeks"] == 5
    assert ends == [4, 6, 8]
