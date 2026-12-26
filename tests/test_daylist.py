"""The next 7 days, one line a day: the best 2 hours, the chance and the margin. Everything here is made up."""
import json
import re
import shutil
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import astro, clock, daylist as DL, db, forecast, selfcheck
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.places import Place
from chforecast.service import Service
from tests.test_forecast_accuracy import demo  # noqa: F401

DENVER = ZoneInfo("America/Denver")
PL = Place(1, "Main property", 33.30, -108.45, True, "own")
NOWHERE = Place(1, "Main property", None, None, False)
FIELDS = {"date", "start", "end", "pct", "margin", "low", "high", "rank", "basis", "temp", "wind", "sky", "property_id",
          "property", "other"}
NUMBERS = ("pct", "margin", "low", "high")
D0 = date(2026, 9, 20)


def at(d, h):
    return datetime.combine(D0 + timedelta(days=d), datetime.min.time()) + timedelta(hours=h)


def hours(days):
    return {at(d, h) for d in days for h in range(24)}


def suns(pl=PL, zone=DENVER):
    return lambda first, n: DL.Sun(first, n, pl, zone)


def table(cams: dict, sun=None, **kw):
    """cams: name -> (days it ran, when visits started)"""
    every = set().union(*(s for _, s in cams.values())) if cams else set()
    return DL.Table({k: hours(d) for k, (d, _) in cams.items()}, {k: s for k, (_, s) in cams.items()}, every,
                    sun or suns(), **kw)


def make(t, now, pl=PL, fc=None, rec=None, zone=DENVER, g="deer_all", name="Any deer"):
    ahead = DL.Sun(now.date(), DL.DAYS + 1, pl, zone)
    r = DL.build(t, DL.conditions(t.sun, rec or {}), ahead, DL.conditions(ahead, fc or {}, rec or {}), pl, fc or {}, now, g, name)
    check(r, now, pl, zone)
    return r


def numbers(x):
    assert 1 <= x["low"] <= x["pct"] <= x["high"] <= 99 and 1 <= x["margin"] <= 98
    assert x["low"] == max(1, x["pct"] - x["margin"]) and x["high"] == min(99, x["pct"] + x["margin"])


def check(r, now=None, pl=None, zone=DENVER):
    """What must hold for every answer, whatever went in."""
    json.dumps(r, allow_nan=False)
    ds = r["days"]
    assert [x["date"] for x in ds] == sorted({x["date"] for x in ds}) and len(ds) <= DL.DAYS
    for x in ds:
        assert set(x) == FIELDS and x["start"][:10] == x["date"]
        start, end = (datetime.fromisoformat(x[k]) for k in ("start", "end"))
        assert end - start == timedelta(hours=2) and (now is None or start >= now)
        assert start.minute in (0, 30)
        if pl is not None and pl.has_location:                  # all of it in shooting light
            rise, sset = astro.sun_times(start.date(), pl.lat, pl.lon, zone)
            for w in [x, *([x["other"]] if x["other"] else [])]:
                assert datetime.fromisoformat(w["start"]) >= rise - timedelta(minutes=30)
                assert datetime.fromisoformat(w["end"]) <= sset + timedelta(minutes=30)
        nums = [x[k] for k in (*NUMBERS, "rank", "basis")]
        assert all(v is None for v in nums) or all(v is not None for v in nums)
        if x["pct"] is not None:
            numbers(x)
            assert x["rank"] == 1 + sum(y["pct"] > x["pct"] for y in ds if y["pct"] is not None)
        if x["other"] is not None:
            o = x["other"]
            assert set(o) == {"start", "end", "basis", *NUMBERS} and o["start"][:10] == x["date"]
            numbers(o)
            assert o["pct"] <= x["pct"] and o["start"] != x["start"]
            assert now is None or datetime.fromisoformat(o["start"]) >= now
        assert x["sky"] in (None, "Clear", "Partly cloudy", "Mostly cloudy", "Cloudy", "Rain", "Snow")
    has = any(x["pct"] is not None for x in ds)
    assert (r["days_reason"] is None) == (has or not ds)


def visits(rng, days, p, h=8.5):
    return {at(d, h) for d in days if rng.random() < p}


# ------------------------------------------------------------------ the list
def test_seven_days_with_a_number_each_and_equal_days_share_a_rank():
    days = range(60)
    t = table({"a": (days, {at(d, 7) for d in days if d % 2})})
    r = make(t, at(60, 21))                                    # after dark: starts tomorrow
    assert [x["date"] for x in r["days"]] == [(D0 + timedelta(days=61 + i)).isoformat() for i in range(7)]
    assert {x["start"][11:16] for x in r["days"]} <= {"06:00", "06:30", "07:00"}
    assert max(x["pct"] for x in r["days"]) - min(x["pct"] for x in r["days"]) <= 2       # no weather: next to nothing
    assert r["days_note"] == DL.NO_DAY and r["days_through"] == at(59, 0).date().isoformat()
    assert 35 <= r["days"][0]["pct"] <= 50
    assert re.fullmatch(r"Deer came [67](:30)?–[89](:30)? AM on 14 of the last 28 days your cameras ran\.", r["days"][0]["basis"])


def test_today_is_in_only_while_a_window_is_left():
    days = range(40)
    t = table({"a": (days, {at(d, 8.5) for d in days})})
    assert at(40, 7).isoformat() <= make(t, at(40, 4))["days"][0]["start"] <= at(40, 8.5).isoformat()
    noon = make(t, at(40, 12))["days"]
    assert noon[0]["date"] == at(40, 0).date().isoformat() and noon[0]["start"] >= at(40, 12).isoformat()
    assert noon[0]["pct"] < noon[1]["pct"] and noon[0]["rank"] == 7            # the good hours have passed today
    assert noon[0]["other"] is None and noon[1]["other"]                       # no morning left either
    assert make(t, at(40, 18))["days"][0]["date"] == at(41, 0).date().isoformat()
    assert make(t, at(40, 23))["days"][0]["date"] == at(41, 0).date().isoformat()


def test_recent_days_count_more_and_a_few_days_are_pulled_to_the_average():
    days = range(80)
    early = make(table({"a": (days, {at(d, 8.5) for d in range(0, 30)})}), at(80, 21))["days"][0]["pct"]
    late = make(table({"a": (days, {at(d, 8.5) for d in range(50, 80)})}), at(80, 21))["days"][0]["pct"]
    assert late > early + 20
    few = make(table({"a": (range(10), {at(d, 8.5) for d in range(10)})}), at(10, 21))["days"][0]
    assert 40 <= few["pct"] < 75                                # 10 of 10 isn't "99%"


@pytest.mark.parametrize("n, ok", [(0, False), (1, False), (9, False), (10, True)])
def test_under_ten_days_there_is_a_reason_and_no_number(n, ok):
    r = make(table({"a": (range(n), set())}), at(max(n, 1), 21))
    assert len(r["days"]) == 7 and (r["days"][0]["pct"] is not None) == ok
    if n and not ok:
        assert r["days_reason"] == (f"No % yet: the cameras have run through these hours on {n} "
                                    f"{'day' if n == 1 else 'days'} so far. It takes 10.")
        assert r["days_note"] is None


def test_old_photos_say_so_and_too_old_ones_get_no_number():
    t = table({"a": (range(60), {at(d, 7) for d in range(0, 60, 2)})})
    fresh = make(t, at(60, 21))
    assert "newest photo" not in fresh["days_note"]
    ten = make(t, at(70, 21))
    assert ten["days"][0]["pct"] and "The newest photo is from Nov 18." in ten["days_note"]
    old = make(t, at(59 + DL.STALE_DAYS + 1, 21))
    assert old["days"][0]["pct"] is None and "too long ago" in old["days_reason"]


def test_weather_is_there_when_known_and_the_number_never_needs_it():
    t = table({"a": (range(30), {at(d, 7) for d in range(0, 30, 2)})})
    now = at(30, 21)
    dry = make(t, now)
    good = {"temp_f": 38.4, "wind_mph": 6.4, "cloud_pct": 70, "precip_in": 0}
    fc = {at(31, h): dict(good) for h in range(24)}
    fc.update({at(32, h): dict(good, precip_in=0.1) for h in range(24)})
    fc.update({at(33, h): dict(good, precip_in=0.1, temp_f=20) for h in range(24)})
    fc.update({at(34, h): {"temp_f": None, "wind_mph": float("inf"), "cloud_pct": 400} for h in range(24)})
    fc.update({at(35, h): dict(good) for h in (8, 16)})         # one hour of the two: not half a number
    wet = make(t, now, fc=fc)
    assert all(abs(a["pct"] - b["pct"]) <= 1 for a, b in zip(wet["days"], dry["days"]))   # no past weather: nothing learned
    assert all(x["temp"] is x["wind"] is x["sky"] is None for x in dry["days"])
    assert [(x["temp"], x["wind"], x["sky"]) for x in wet["days"][:4]] == [
        (38, 6, "Mostly cloudy"), (38, 6, "Rain"), (20, 6, "Snow"), (None, None, None)]
    assert wet["days"][4]["temp"] is None


# ------------------------------------------------------------------ several cameras
def two_cams(together: int):
    """A busy camera until day 60 (a deer 60% of mornings); a slower one beside the same deer (its share about 1 in 3)
    from `together` days before that, alone since."""
    rng = np.random.default_rng(4)
    busy = visits(rng, range(60), 0.6)
    slow = visits(rng, range(60 - together, 90), 0.27)
    return busy, slow


def pct_on(busy, slow, day, start):
    b = {h for h in busy if h < at(day, 0)}
    s = {h for h in slow if h < at(day, 0)}
    cams = {"busy": (range(min(day, 60)), b)}
    if day > start:
        cams["slow"] = (range(start, day), s)
    return make(table(cams), at(day - 1, 21))["days"][0]["pct"]


def test_switching_from_a_busy_camera_to_a_slower_one_fakes_no_jump_or_drop():
    busy, slow = two_cams(50)
    runs = [pct_on(busy, slow, d, 10) for d in range(56, 90, 3)]
    assert max(abs(a - b) for a, b in zip(runs, runs[1:])) <= 12
    assert abs(runs[-1] - runs[0]) <= 20                        # read as fewer deer, it would halve
    plain = 100 * np.mean([at(d, 8.5) in slow for d in range(60, 90)])
    assert runs[-1] > plain + 5


def test_a_second_camera_doesnt_make_twice_the_deer():
    rng = np.random.default_rng(5)
    days = range(60)
    a, b = visits(rng, days, 0.4), visits(rng, days, 0.4)
    one = make(table({"a": (days, a)}), at(60, 21))["days"][0]["pct"]
    two = make(table({"a": (days, a), "b": (days, b)}), at(60, 21))["days"][0]["pct"]
    either = 100 * len({h.date() for h in a | b}) / 60
    assert abs(two - one) <= 12 and two < either


def test_a_camera_taken_down_is_not_the_yardstick():
    days = range(60)
    busy, slow = {at(d, 7) for d in days}, {at(d, 7) for d in days if d % 4 == 0}
    cams = {"busy": (days, busy), "slow": (days, slow)}
    q, w = (DL.rates(table(cams, **kw), [60])[0][0] for kw in ({}, {"skip_ref": {"busy"}}))
    assert w.max() <= q.max()
    assert DL.shares(table(cams), 0, 60)[0] == 1 and DL.shares(table(cams, skip_ref={"busy"}), 0, 60)[1] == 1
    assert DL.shares(table(cams, skip_ref={"busy", "slow"}), 0, 60).max() == 1   # all of them: still a number


def test_a_gap_isnt_a_run_of_days_without_deer():
    days = [*range(20), *range(40, 60)]
    t = table({"a": (days, {at(d, 7) for d in days if d % 2})})
    solid = table({"a": (range(60), {at(d, 7) for d in days if d % 2})})
    assert make(t, at(60, 21))["days"][0]["pct"] > make(solid, at(60, 21))["days"][0]["pct"]


# ------------------------------------------------------------------ the margin
def test_the_margin_holds_the_chance_about_eight_times_out_of_ten():
    """Seasons whose activity wanders from week to week, as real ones do, and here the true chance is known. The margin
    is worked out from the past only."""
    held = n = 0
    for seed in range(80):
        rng = np.random.default_rng(seed)
        z = np.cumsum(rng.normal(0, 0.45, 15)) * 0.7 + rng.normal(-0.5, 0.4)
        p = 1 / (1 + np.exp(-np.repeat(z, 7)))
        seen = {at(d, 7.5) for d in range(91) if rng.random() < p[d]} | {at(d, 13) for d in range(91) if rng.random() < .1}
        x = make(table({"a": (range(91), seen)}), at(90, 21))["days"][0]
        if x["start"][11:13] > "09":
            continue                                            # a window without the deer: another chance
        held += x["low"] <= 100 * p[92] <= x["high"]
        n += 1
    assert n > 60 and 0.7 <= held / n <= 0.95


def test_the_luck_of_a_week_is_taken_out_but_never_the_plain_count():
    p = np.full(20, 0.5)
    lucky = np.stack([np.arange(20), p, p + 0.18 * (-1.0) ** np.arange(20), np.full(20, 0.25 / 7)], 1)
    assert DL.miss_size(lucky) < DL.miss_size(lucky, luck=True) < 0.4
    assert DL.margin(0.5, 0.0, eff=10) == round(100 * 1.2816 * 0.5 / 5)          # a perfect record on 10 days proves little
    assert DL.margin(0.5, 0.0, eff=10) > DL.margin(0.5, 0.0, eff=60)


# ------------------------------------------------------------------ one day against another
def cold_season(effect, seed=1, n=100):
    """Deer come more when it's colder than the day before, by effect (log odds per 10 degrees)."""
    rng = np.random.default_rng(seed)
    temps = 45 + np.cumsum(rng.normal(0, 7, n + 9) - 0.0)
    temps -= np.linspace(0, temps[-1] - 45, n + 9)
    rec = {at(d, h): {"temp_f": float(temps[d]), "wind_mph": 5.0, "precip_in": 0.0} for d in range(n + 9) for h in range(24)}
    drop = np.diff(temps, prepend=temps[0]) / 10
    p = 1 / (1 + np.exp(effect * drop))
    return {at(d, 7.5) for d in range(n) if rng.random() < p[d]}, rec, drop


def test_what_past_days_support_moves_a_day_and_nothing_else_does():
    n = 100
    slopes = {}
    for effect in (0.0, 2.0):
        got = []
        for seed in range(12):
            seen, rec, drop = cold_season(effect, seed)
            t = table({"a": (range(n), seen)})
            got.append(DL.Replay(t, DL.conditions(t.sun, rec)).slopes[0])
        slopes[effect] = np.array(got)
    assert abs(slopes[0.0].mean()) < 0.05 and np.abs(slopes[0.0]).max() < 0.3    # nothing there: next to nothing
    assert -2 < slopes[2.0].mean() < -0.2                                       # there: found, and held back
    seen, rec, drop = cold_season(2.0)
    r = make(table({"a": (range(n), seen)}), at(n - 1, 21), fc=rec, rec=rec)["days"]
    pct = np.array([x["pct"] for x in r])
    assert len(set(pct)) > 1 and np.corrcoef(pct, drop[n:n + 7])[0, 1] < -0.7
    assert len({x["start"][11:] for x in r}) <= 2                               # weather never flips the half of the day


def test_equal_days_stay_equal():
    seen, _, _ = cold_season(0.0)
    same = {at(d, h): {"temp_f": 40.0, "wind_mph": 5.0, "precip_in": 0.0} for d in range(120) for h in range(24)}
    t = table({"a": (range(100), seen)})
    x = DL.conditions(t.sun, same)
    assert np.allclose(DL.around(x)[:, :3], 0) and np.allclose(DL.Replay(t, x).slopes[:3], 0)
    assert np.allclose(DL.centered(np.full((7, 4), np.nan)), 0)
    assert np.isnan(DL.conditions(t.sun, {})[:, :3]).all()


def test_the_window_follows_the_sun_and_the_photos():
    """Deer 90 minutes after sunrise, from September into December: sunrise moves by over an hour, and the clock changes."""
    n = 80
    sun = DL.Sun(D0, n, PL, DENVER)
    seen = {at(d, 0) + timedelta(minutes=float(sun.rise[d]) + 90) for d in range(n)}
    r = make(table({"a": (range(n), seen)}), at(n - 1, 21))["days"]
    for x in r:
        rise, _ = astro.sun_times(date.fromisoformat(x["date"]), PL.lat, PL.lon, DENVER)
        assert datetime.fromisoformat(x["start"]) <= rise + timedelta(minutes=90) < datetime.fromisoformat(x["end"])
    assert r[0]["pct"] >= 70
    late = {at(d, 0) + timedelta(minutes=float(sun.sset[d]) - 20) for d in range(n)}
    x = make(table({"a": (range(n), late)}), at(n - 1, 21))["days"][0]
    assert x["start"][11:13] >= "14" and x["other"]["start"][11:13] <= "11" and x["pct"] > x["other"]["pct"] + 20


def test_the_solver_finds_the_likeliest_rate():
    rng = np.random.default_rng(0)
    for q in (0, .05, .5, .95):
        w, E = rng.random((2, 60, 3)), rng.choice([.25, .56, 1, 1.56], (2, 60, 3))
        y, m = rng.random((2, 60, 3)) < q, np.full((2, 1), .2)
        a = DL._solve(w, y, E, m, 15)
        slope = (w * y * E / np.expm1(a[:, None] * E)).sum(1) + 15 * m / np.expm1(a) - (w * ~y * E).sum(1) - 15 * (1 - m)
        assert np.abs(slope).max() < 0.01


def test_a_season_that_swings_gets_a_wider_margin_than_a_steady_one():
    days = range(98)
    steady = make(table({"a": (days, {at(d, 7) for d in days if d % 2})}), at(98, 21))["days"][0]
    swings = make(table({"a": (days, {at(d, 7) for d in days if (d // 14) % 2})}), at(98, 21))["days"][0]
    assert swings["margin"] > steady["margin"] >= 5
    assert DL.margin(0.5, DL.miss_size(np.zeros((0, 4)))) >= 35           # nothing checked yet: wide


@pytest.mark.parametrize("seen", [set(), {(d, h) for d in range(50) for h in range(24)}])
def test_never_and_always_stay_inside_1_to_99(seen):
    r = make(table({"a": (range(50), {at(*x) for x in seen})}), at(50, 21))["days"][0]
    assert r["pct"] <= 2 or r["pct"] >= 97
    assert r["margin"] >= 1


# ------------------------------------------------------------------ light, clocks, junk
@pytest.mark.parametrize("d, lat, zone", [(date(2026, 10, 30), 33.3, "America/Denver"), (date(2027, 3, 12), 36.07, "America/Chicago"),
                                          (date(2026, 6, 20), 70.0, "America/Anchorage"), (date(2026, 12, 21), 71.0, "America/Anchorage")])
def test_every_window_is_inside_the_light(d, lat, zone):
    z = ZoneInfo(zone)
    s = DL.Sun(d, 6, Place(1, "x", lat, -108.45, True), z)
    for i in range(6):
        midnight = datetime.combine(d + timedelta(days=i), datetime.min.time())
        for w in np.where(s.legal[i])[0]:
            start = midnight + timedelta(minutes=30 * int(w))
            rise, sset = astro.sun_times(start.date(), lat, -108.45, z)
            assert rise - timedelta(minutes=30) <= start and start + timedelta(hours=2) <= sset + timedelta(minutes=30)
            assert astro.shooting_light(start, lat, -108.45, z) or start.minute
    none = DL.Sun(d, 1, NOWHERE, z)
    assert none.legal[0].nonzero()[0].tolist() == list(range(12, 33))            # 6 AM to 4 PM starts


@pytest.mark.parametrize("change", [date(2026, 11, 1), date(2027, 3, 14)])
def test_the_clock_change_moves_no_day(change):
    n = 40
    first = change - timedelta(days=n + 2)
    hrs = {datetime.combine(first + timedelta(days=d), datetime.min.time()) + timedelta(hours=h) for d in range(n) for h in range(24)}
    t = DL.Table({"a": hrs}, {}, {h for h in hrs if h.hour == 8 and h.day % 2}, suns())
    now = datetime.combine(first + timedelta(days=n), datetime.min.time())
    r = make(t, now)
    assert len(r["days"]) == 7 and change.isoformat() in [x["date"] for x in r["days"]]


def test_days_without_two_hours_of_light_are_left_out():
    t = table({"a": (range(40), {at(d, 12) for d in range(40)})})
    far = Place(1, "Far north", 85.0, -108.45, True)
    r = make(t, datetime(2026, 12, 20, 9), pl=far)
    assert len(r["days"]) < 7 or all(x["pct"] is None for x in r["days"])


def test_no_location_says_which_daylight_it_used():
    t = table({"a": (range(40), {at(d, 7) for d in range(40)})}, sun=suns(NOWHERE))
    r = make(t, at(40, 21), pl=NOWHERE)
    assert r["days"][0]["pct"] and DL.NO_LIGHT in r["days_note"] and "Settings" not in r["days_note"]


def test_junk_times_and_no_cameras():
    t = DL.Table({}, {}, set(), suns())
    assert make(t, at(0, 5))["days"][0]["pct"] is None
    t = DL.Table({"a": hours(range(20)), "b": set()}, {"a": {datetime(1999, 1, 1), datetime(2999, 1, 1)}, "zz": {at(3, 7)}},
                 {datetime(1999, 1, 1), datetime(2999, 1, 1), at(3, 7)}, suns())
    assert t.keys == ["a"] and make(t, at(20, 21))["days"][0]["pct"] is not None


def test_the_words():
    assert DL.who("turkey", "Turkey") == "A turkey" and DL.who("opossum", "Opossum") == "An opossum"
    assert DL.who("buck", "Buck") == "Bucks" and DL.who("any", "Any animal") == "Animals"
    assert DL._clock(at(0, 11)) == "11 AM–1 PM" and DL._clock(at(0, 10)) == "10 AM–12 PM"
    assert DL._clock(at(0, 6.5)) == "6:30–8:30 AM" and DL._clock(at(0, 11.5)) == "11:30 AM–1:30 PM"


# ------------------------------------------------------------------ in the forecast and the API
def settings(d, **kw):
    return Settings(data_dir=d, tz="America/Denver", api_token="test-token", weather_enabled=False,
                    **{"lat": 33.30, "lon": -108.45, **kw})


@pytest.fixture
def season(demo, tmp_path):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    last = datetime.fromisoformat(con.execute("SELECT max(ts) FROM photos WHERE status = 'done'").fetchone()[0])
    was = clock.pinned()
    clock.pin(last.replace(tzinfo=DENVER) + timedelta(hours=1))
    yield con, tmp_path
    clock.pin(was)


def lists(f):
    return [*f["animals"].values(), *f["skipped"].values(), *(a for p in f["properties"] for a in p["animals"].values())]


def test_every_animal_has_the_list_without_weather_check_or_card(season):
    con, d = season
    with con:
        con.execute("DELETE FROM meta WHERE key = ?", (selfcheck.MODEL_META,))   # just upgraded: no check yet
    f = forecast.build(con, settings(d))
    assert f["animals"] and not f["animals"]["deer_all"]["show_pct"]
    for a in lists(f):
        check(a)
        assert len(a["days"]) == 7 and a["days"][0]["pct"] is not None
    per = {p["property_id"]: p["animals"]["deer_all"]["days"] for p in f["properties"]}
    for i, x in enumerate(f["animals"]["deer_all"]["days"]):
        assert x["pct"] == max(v[i]["pct"] for v in per.values()) == per[x["property_id"]][i]["pct"]
    # one camera, and a share key's wording
    cam = con.execute("SELECT camera FROM cameras LIMIT 1").fetchone()[0]
    one = forecast.for_guest(forecast.build(con, settings(d), [cam]))
    for a in lists(one):
        check(a)
        assert "Settings" not in json.dumps([a["days_note"], a["days_reason"]])
    # no location anywhere
    with con:
        con.execute("UPDATE properties SET lat = NULL, lon = NULL")
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")
    for a in lists(forecast.build(con, settings(d, lat=None, lon=None))):
        check(a)
        assert DL.NO_LIGHT in a["days_note"]


def test_one_property_of_several_without_a_location_is_said(season):
    con, d = season
    with con:
        con.execute("UPDATE properties SET lat = 33.3, lon = -108.45")
        con.execute("UPDATE properties SET lat = NULL, lon = NULL WHERE property_id = 2")
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")
    f = forecast.build(con, settings(d, lat=None, lon=None))
    assert "One property has no location" in f["animals"]["deer_all"]["days_note"]


def test_the_api_cuts_by_days_and_keeps_share_scope(season):
    con, d = season
    s = settings(d)
    with con:
        con.execute("DELETE FROM forecasts")
        forecast._store(con, "", forecast.build(con, s))
    c = TestClient(create_app(Service(s)))
    admin = {"Authorization": "Bearer test-token"}
    full = c.get("/api/v1/forecast", headers=admin).json()
    for a in lists(full):                                       # also when the list starts tomorrow
        check(a)
        assert len(a["days"]) == 7
    one = c.get("/api/v1/forecast?days=1", headers=admin).json()
    for a in lists(one):
        check(a)
        assert len(a["days"]) == 1 and DL.NO_DAY not in (a["days_note"] or "")
    cam = con.execute("SELECT camera FROM cameras ORDER BY camera LIMIT 1").fetchone()[0]
    key = c.post("/api/v1/share-keys", headers=admin, json={"label": "Neighbor", "scopes": ["forecast"], "cameras": [cam]})
    assert key.status_code == 201, key.text
    mine = c.get("/api/v1/forecast", headers={"Authorization": "Bearer " + key.json()["token"]}).json()
    want = forecast.build(con, s, [cam])
    assert mine["animals"]["deer_all"]["days"] == want["animals"]["deer_all"]["days"]
    assert {x["property_id"] for a in lists(mine) for x in a["days"]} == {want["properties"][0]["property_id"]}
    # a forecast stored by an older version has no list: served as it is until it's rebuilt
    old = forecast.build(con, s)
    for a in lists(old):
        for k in ("days", "days_note", "days_reason", "days_through"):
            a.pop(k)
    with con:
        con.execute("DELETE FROM forecasts")
        forecast._store(con, "", old)
    r = c.get("/api/v1/forecast?days=3", headers=admin)
    assert r.status_code == 200 and "days" not in r.json()["animals"]["deer_all"]


def test_it_costs_little(season):
    con, d = season
    s = settings(d)
    forecast.build(con, s)
    t0 = time.process_time()
    forecast.build(con, s)
    whole = time.process_time() - t0
    spent, inner = [0.0], forecast.day_list

    def timed(*a):
        t = time.process_time()
        try:
            return inner(*a)
        finally:
            spent[0] += time.process_time() - t
    forecast.day_list = timed
    try:
        forecast.build(con, s)
    finally:
        forecast.day_list = inner
    assert spent[0] < 0.7 * whole + 0.2
