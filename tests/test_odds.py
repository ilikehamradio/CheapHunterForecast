"""The odds by time of day: a plain count of the last 3 weeks, its range and trend, and what goes beside it. Everything
here is made up."""
import functools
import json
import shutil
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import astro, clock, db, forecast, odds as O, selfcheck, weather
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.places import Place
from chforecast.service import Service
from tests.oldschema import drop_columns
from tests.test_forecast_accuracy import demo  # noqa: F401

DENVER = ZoneInfo("America/Denver")
PL = Place(1, "Main property", 33.30, -108.45, True, "own")
NOWHERE = Place(1, "Main property", None, None, False)
FIELDS = {"start", "end", "pct", "low", "high", "hits", "days", "basis", "trend", "before_hits", "before_days", "trend_basis",
          "property_id", "property"}
DAY = {"date", "light_start", "light_end", "temp_low", "temp_high", "wind_mph", "wind_dir", "sky", "flag", "rank", "moon", "best"}
D0 = date(2026, 9, 20)


def at(d, h=0.0):
    return datetime.combine(D0 + timedelta(days=d), datetime.min.time()) + timedelta(hours=h)


def hours(days, hs=range(24)):
    return {at(d, h) for d in days for h in hs}


def lit(d, pl=PL, zone=DENVER):
    return O.light(D0 + timedelta(days=d), pl, zone)


def dawn(d, after=60):
    """after minutes into shooting light"""
    return at(d) + timedelta(minutes=lit(d)[0] + after)


def dusk(d, before=60):
    return at(d) + timedelta(minutes=lit(d)[1] - before)


def history(cams, starts, pl=PL, zone=DENVER):
    return O.History(cams, starts, functools.partial(O.light, pl=pl, zone=zone))


def make(cams, starts, now, pl=PL, fc=None, zone=DENVER, g="deer_all", name="Any deer"):
    r = O.combine([O.build(history(cams, starts, pl, zone), pl, fc or {}, now, g, name)])
    check(r, now, pl, zone)
    return r


def check(r, now=None, pl=None, zone=DENVER):
    """What must hold for every answer, whatever went in."""
    json.dumps(r, allow_nan=False)
    assert set(r["odds"]) == set(O.PARTS)
    for k, x in r["odds"].items():
        if x is None:
            continue
        assert set(x) == FIELDS
        assert 0 <= x["hits"] <= x["days"] and x["days"] >= O.MIN_DAYS and x["pct"] == int(100 * x["hits"] / x["days"] + .5)
        assert 1 <= x["low"] < x["high"] <= 99 and max(1, x["pct"]) >= x["low"] and min(99, x["pct"]) <= x["high"]
        assert f"on {x['hits']} of the {x['days']} days" in x["basis"]
        assert x["trend"] in ("up", "down", "steady", None) and (x["trend_basis"] is not None) == (x["trend"] in ("up", "down"))
        a, b = datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["end"])
        assert now is None or a >= now - timedelta(minutes=1)
        assert k == "midday" or abs((b - a).total_seconds() - 7200) <= 60
        if pl is not None and pl.has_location:                       # all of it in shooting light
            rise, sset = astro.sun_times(a.date(), pl.lat, pl.lon, zone)
            assert a >= rise - timedelta(minutes=31) and b <= sset + timedelta(minutes=31)
    assert (r["odds_reason"] is None) == any(r["odds"].values())
    assert [x["hour"] for x in r["by_hour"]] == sorted({x["hour"] for x in r["by_hour"]})
    assert all(set(x) == {"hour", "hits", "days"} and 0 <= x["hits"] <= x["days"] and x["days"] > 0 and 0 <= x["hour"] <= 23 for x in r["by_hour"])
    assert len(r["days"]) <= O.DAYS and all(set(x) == DAY and x["flag"] is None for x in r["days"])
    assert [x["date"] for x in r["days"]] == sorted({x["date"] for x in r["days"]})
    assert [x["date"] for x in r["recent"]] == sorted((x["date"] for x in r["recent"]), reverse=True)
    for x in r["recent"]:
        assert set(x) == {"date", "light_start", "light_end", "running", "visits", "moon"}
        assert all(0 <= a < b <= 24 for a, b in x["running"])
        assert all(set(v) == {"ts", "daylight", "property_id"} and v["ts"][:10] == x["date"] for v in x["visits"])


# ------------------------------------------------------------------ the count
def test_the_percent_is_the_plain_count_of_the_last_three_weeks():
    n = 60
    seen = {dawn(d) for d in range(n - 21, n - 14)} | {dusk(d) for d in range(0, n - 21)} | {dusk(n - 3)}
    r = make({"a": hours(range(n))}, seen, at(n, 0))
    m, mid, e = (r["odds"][k] for k in O.PARTS)
    assert (m["hits"], m["days"], m["pct"]) == (7, 21, 33) and m["low"] < 33 < m["high"]
    assert (mid["hits"], mid["days"], mid["pct"]) == (0, 21, 0)
    assert (e["hits"], e["days"], e["pct"]) == (1, 21, 5)            # a busy month before it changes nothing
    assert m["basis"] == ("Deer came in the first 2 hours of shooting light on 7 of the 21 days a camera ran, in the 3 weeks "
                          f"through {at(n - 1):%b} {at(n - 1).day}.")
    assert e["trend"] == "down" and e["trend_basis"] == "1 of the last 21 evenings, 21 of 21 before that."
    assert m["trend"] == "up" and mid["trend"] == "steady" and mid["trend_basis"] is None
    assert r["odds_through"] == at(n - 1).date().isoformat()


def test_the_edges_of_the_two_hours():
    n = 30
    for part, inside, out in (("morning", dawn(20, 0.5), dawn(20, -0.5)), ("morning", dawn(20, 119.5), dawn(20, 120.5)),
                              ("evening", dusk(20, 0.5), dusk(20, -0.5)), ("evening", dusk(20, 119.5), dusk(20, 120.5))):
        got = [make({"a": hours(range(n))}, {t}, at(n))["odds"][part]["hits"] for t in (inside, out)]
        assert got == [1, 0], (part, inside, out)
    assert make({"a": hours(range(n))}, {dawn(20, 120.5)}, at(n))["odds"]["midday"]["hits"] == 1


def test_a_day_without_a_camera_is_no_day_not_a_day_without_deer():
    days = [*range(0, 40), *range(50, 60)]
    r = make({"a": hours(days)}, {dawn(d) for d in days}, at(60))["odds"]
    assert (r["morning"]["hits"], r["morning"]["days"]) == (11, 11)
    # a camera that came on at noon: that morning doesn't count, its evening does
    r = make({"a": hours(range(20)) | hours([20], range(12, 24))}, set(), at(21))["odds"]
    assert r["morning"]["days"] == 20 and r["evening"]["days"] == 21 and r["midday"]["days"] == 20


def test_too_few_days_in_three_weeks_counts_eight_and_says_so():
    days = [*range(0, 30), *range(50, 56)]
    m = make({"a": hours(days)}, {dawn(d) for d in range(0, 30)}, at(56))["odds"]["morning"]
    assert (m["hits"], m["days"]) == (30, 36) and m["trend"] is None and m["before_hits"] is None
    assert "in the 8 weeks through" in m["basis"] and "too few days in the last 3" in m["basis"]


@pytest.mark.parametrize("n, ok", [(0, False), (1, False), (6, False), (7, True)])
def test_under_seven_days_there_is_a_reason_and_no_number(n, ok):
    r = make({"a": hours(range(n))}, set(), at(max(n, 1)))
    assert (r["odds"]["morning"] is not None) == ok and len(r["days"]) == 7
    if n and not ok:
        assert r["odds_reason"] == (f"No % yet: a camera has run through the morning or evening hours on {n} "
                                    f"{'day' if n == 1 else 'days'} so far. It takes 7.")


def test_old_photos_say_so_and_too_old_ones_get_no_number():
    cams, seen = {"a": hours(range(60))}, {dawn(d) for d in range(0, 60, 2)}
    assert "newest photo" not in (make(cams, seen, at(60))["odds_note"] or "")
    ten = make(cams, seen, at(70))
    assert ten["odds"]["morning"] and "The newest photo is from Nov 18." in ten["odds_note"]
    old = make(cams, seen, at(59 + O.STALE_DAYS + 1))
    assert not any(old["odds"].values()) and "too long ago" in old["odds_reason"]


def test_often_just_outside_is_said_and_rarely_isnt():
    n = 30
    early = {dawn(d, -20) for d in range(n) if d % 2}
    b = make({"a": hours(range(n))}, early, at(n))["odds"]["morning"]["basis"]
    assert b.endswith(" On 11 other days, one came in the hour before that.") or b.endswith(" On 10 other days, one came in the hour before that.")
    assert "other days" not in make({"a": hours(range(n))}, {dawn(25, -20), dawn(27, -20)}, at(n))["odds"]["morning"]["basis"]
    late = {dusk(d, 150) for d in range(n) if d % 2}
    assert "in the hour before that" in make({"a": hours(range(n))}, late, at(n))["odds"]["evening"]["basis"]


def test_the_hours_count_the_same_days_as_the_odds():
    n = 60
    cams = {"a": hours(range(n - 5)) | hours(range(n - 5, n), range(8, 24)), "b": hours(range(n - 2, n), range(7, 9))}
    seen = {at(d, 7.5) for d in range(0, n, 2)} | {at(n - 1, 7.7), at(n - 1, 12.1), at(n - 40, 15)}
    r = make(cams, seen, at(n))
    got = {x["hour"]: (x["hits"], x["days"]) for x in r["by_hour"]}
    assert got[7] == (sum(d % 2 == 0 for d in range(n - 21, n - 5)) + 2, 18)     # 16 days of a, 2 of b
    assert got[12] == (1, 21) and got[15] == (0, 21) and got[3] == (0, 16)
    assert min(got[7][1], got[8][1]) >= r["odds"]["morning"]["days"]
    # the odds fall back on 8 weeks: so do the hours
    days = [*range(0, 30), *range(50, 56)]
    r = make({"a": hours(days)}, set(), at(56))
    assert r["odds"]["morning"]["days"] == 36 and {x["days"] for x in r["by_hour"]} == {36} and len(r["by_hour"]) == 24
    assert make({}, set(), at(0, 5))["by_hour"] == [] == make({"a": hours(range(20))}, set(), at(90))["by_hour"]


def test_the_compass():
    assert [O.compass(x) for x in (0, 22, 23, 90, 337, 338, 360, None, -5, 400)] == ["N", "N", "NE", "E", "NW", "N", "N", None, None, None]


# ------------------------------------------------------------------ the trend and the note
def test_a_trend_takes_more_than_chance():
    assert O.differ(1, 15, 15, 21) and not O.differ(7, 15, 10, 21)
    assert not O.differ(0, 21, 3, 21) and O.differ(0, 21, 6, 21)
    assert not O.differ(0, 7, 0, 7) and not O.differ(7, 7, 7, 7)
    rng = np.random.default_rng(1)                                  # nothing changed: rarely said
    wrong = np.mean([O.differ(int(rng.binomial(21, .4)), 21, int(rng.binomial(21, .4)), 21) for _ in range(2000)])
    assert wrong < 0.05


@pytest.mark.parametrize("before, after, want", [(.7, .05, "down"), (.1, .7, "up")])
def test_evenings_that_stop_within_a_week_are_followed_within_three(before, after, want):
    took, said = [], []
    for seed in range(12):
        rng = np.random.default_rng(seed)
        p = [before if d < 45 else after if d >= 50 else before + (after - before) * (d - 45) / 5 for d in range(80)]
        h = history({"a": hours(range(80))}, {dusk(d) for d in range(80) if rng.random() < p[d]})
        first = trend = None
        for d in range(46, 80):
            h.through = at(d - 1).date()
            x = O.one(h, "evening", "deer_all", "Any deer")
            if first is None and abs(x["pct"] / 100 - after) <= 0.15:
                first = d - 45
            if trend is None and x["trend"] == want:
                trend = d - 45
        took.append(first or 99)
        said.append(trend or 99)
    assert np.median(took) <= 22 and np.median(said) <= 18


def test_a_camera_swap_is_said_with_the_trend():
    cams = {"busy": hours(range(30)), "slow": hours(range(30, 60))}
    seen = {dusk(d) for d in range(38)}
    e = make(cams, seen, at(60))["odds"]["evening"]
    assert e["trend"] == "down" and e["trend_basis"].endswith("The cameras changed in that time, which can be part of it.")
    same = make({"a": hours(range(60)), "b": hours(range(60))}, seen, at(60))["odds"]["evening"]
    assert same["trend"] == "down" and "cameras changed" not in same["trend_basis"]


def test_the_note_only_says_what_the_counts_support():
    n = 40
    say = lambda m, e: make({"a": hours(range(n))}, {dawn(d) for d in range(n - m, n)} | {dusk(d) for d in range(n - e, n)}, at(n))["odds_note"]
    assert say(12, 2) == "Mornings are clearly better right now."
    assert say(2, 12) == "Evenings are clearly better right now."
    assert say(8, 8) == say(8, 7) == "Morning and evening are about even."
    assert say(9, 5) is None


# ------------------------------------------------------------------ the range
def test_the_range_is_what_luck_alone_can_do_to_a_count():
    rng = np.random.default_rng(3)
    for p in (.1, .3, .5, .8):
        got = [O.outside(int(h), 21) for h in rng.binomial(21, p, 1000)]
        assert np.mean([low <= 100 * p <= high for low, high in got]) >= 0.72
    assert O.outside(0, 21)[0] == 1 and O.outside(0, 21)[1] <= 8 and O.outside(21, 21)[1] == 99
    for days in (7, 14, 21, 56):
        got = [O.outside(h, days) for h in range(days + 1)]
        assert got == sorted(got) and all(1 <= a < b <= 99 for a, b in got)


# ------------------------------------------------------------------ the days, the visits, weather and light
def test_the_window_is_the_next_one_that_hasnt_started():
    cams, seen, today, morrow = {"a": hours(range(40))}, {dawn(d) for d in range(40)}, at(40).date().isoformat(), at(41).date().isoformat()
    starts = lambda h: [make(cams, seen, at(40, h))["odds"][k]["start"][:10] for k in O.PARTS]
    assert starts(4) == [today] * 3 and starts(8) == [morrow, today, today]
    assert starts(12) == [morrow, morrow, today] and starts(20) == [morrow] * 3
    assert [make(cams, seen, at(40, h))["days"][0]["date"] for h in (4, 12, 23)] == [today, today, morrow]


def test_the_recent_days_list_hours_and_visits():
    n = 30
    cams = {"a": hours(range(n - 2)) | hours([n - 1], range(0, 9)) | hours([n - 1], range(12, 14)), "b": hours([n - 1], range(8, 10))}
    seen = {dawn(n - 1), at(n - 1, 2), dusk(n - 5), at(0, 1)}
    r = make(cams, seen, at(n - 1, 21))
    assert len(r["recent"]) == O.RECENT and r["recent"][0]["date"] == at(n - 1).date().isoformat()
    assert r["recent"][0]["running"] == [[0, 10], [12, 14]] and r["recent"][1]["running"] == [] and r["recent"][2]["running"] == [[0, 24]]
    assert [v["daylight"] for v in r["recent"][0]["visits"]] == [False, True]
    assert r["last_daylight"]["ts"] == dawn(n - 1).strftime(O.ISO)
    assert make({"a": hours(range(n))}, {at(3, 1)}, at(n))["last_daylight"] is None


def test_several_properties_show_the_best_of_each_part_and_every_visit_once():
    other = Place(2, "Creek", 33.3, -108.45, True, "own")
    n, now = 30, at(30)
    a = O.build(history({"a": hours(range(n), range(0, 12))}, {dawn(d) for d in range(n)}), PL, {}, now, "deer_all", "Any deer")
    b = O.build(history({"b": hours(range(n), range(10, 24))}, {dusk(d) for d in range(n)} | {dawn(29)}, other), other, {}, now, "deer_all", "Any deer")
    r = O.combine([a, b])
    check(r)
    assert r["odds"]["morning"]["property"] == "Main property" and r["odds"]["evening"]["property_id"] == 2
    assert r["recent"][1]["running"] == [[0, 24]] and [v["property_id"] for v in r["recent"][1]["visits"]] == [1, 2]
    assert {x["hour"]: x["days"] for x in r["by_hour"]} == dict.fromkeys(range(24), 21)       # a day at both is one day
    assert a["parts"]["evening"] is None and a["parts"]["morning"]["property_id"] == 1     # untouched


def test_the_coming_days_weather():
    good = {"temp_f": 38.4, "wind_mph": 6.4, "cloud_pct": 70, "precip_in": 0, "wind_dir": 350}
    fc = {at(31, h): dict(good, temp_f=30 + h, wind_dir=(350 if h % 2 else 10)) for h in range(24)}
    fc.update({at(32, h): dict(good, precip_in=0.1 if h == 12 else 0, wind_dir=h * 15 % 360) for h in range(24)})
    fc.update({at(33, h): dict(good, precip_in=0.1, temp_f=20, wind_dir=None) for h in range(24)})
    fc.update({at(34, h): {"temp_f": None, "wind_mph": float("inf"), "cloud_pct": 400, "wind_dir": -5} for h in range(24)})
    fc.update({at(35, h): dict(good, wind_mph=0) for h in range(24)})
    fc[at(36, 12)] = dict(good)                                     # one hour of the day: not half a number
    r = make({"a": hours(range(30))}, set(), at(30, 21), fc=fc)["days"]
    keys = ("wind_mph", "wind_dir", "sky")
    assert [tuple(x[k] for k in keys) for x in r[:6]] == [
        (6, "N", "Mostly cloudy"), (6, "S", "Rain"), (6, None, "Snow"), (None, None, None), (0, None, "Mostly cloudy"), (None, None, None)]
    assert 34 <= r[0]["temp_low"] < r[0]["temp_high"] <= 50 and r[5]["temp_low"] is None
    assert all(x["light_start"][:10] == x["date"] < x["light_end"] for x in r)


def test_the_days_rank_by_their_best_sit():
    days = [{"date": f"2026-12-{d}", "rank": None} for d in range(27, 32)]
    r = O.set_ranks({"days": days}, {"2026-12-27": .2, "2026-12-28": .31, "2026-12-29": .2 + 1e-9, "2026-12-31": .05, "2026-12-26": .9})
    assert [x["rank"] for x in r["days"]] == [2, 1, 2, None, 4]
    assert [x["rank"] for x in O.set_ranks({"days": [dict(x) for x in days]}, {})["days"]] == [None] * 5
    # the day's best sit, cut to its shooting light; none for a day without a chance
    lit_day = {"date": "2026-12-27", "light_start": "2026-12-27T06:21:00", "light_end": "2026-12-27T17:05:00"}
    sit = {"start": datetime(2026, 12, 27, 6), "end": datetime(2026, 12, 27, 8), "property_id": 1, "property": "West Fork"}
    x = O.set_ranks({"days": [dict(lit_day), {**lit_day, "date": "2026-12-28", "best": None}]}, {"2026-12-27": .2}, {"2026-12-27": sit})["days"]
    assert x[0]["best"] == {**sit, "start": "2026-12-27T06:21:00", "end": "2026-12-27T08:00:00"} and x[1]["best"] is None
    hs = [at(0, h) for h in (6, 7, 8, 10, 11)]                        # a gap in the hours is no sit
    assert [i for _, i in forecast.sit_chances(hs, [.1] * 5, [True, True, False, True, True])] == [0, 3]


def test_the_ranks_follow_the_best_sit_cards(season):
    con, d = season
    f = forecast.build(con, settings(d))
    for x in f["animals"].values():
        first = [q["date"] for q in x["days"] if q["rank"] == 1]
        listed = {q["date"] for q in x["days"]}
        top = next((w["start"][:10] for w in x["windows"] if w["start"][:10] in listed), None)
        assert sorted(q["rank"] for q in x["days"] if q["rank"])[:1] == [1] and top in first
        for q in x["days"]:                                            # the best time, inside that day's light; the moon's times
            assert (q["best"] is None) == (q["rank"] is None)
            assert q["best"] is None or q["light_start"] <= q["best"]["start"] < q["best"]["end"] <= q["light_end"]
            assert q["moon"]["phase"] and all(v is None or v[:10] == q["date"] for k, v in q["moon"].items() if k != "phase")
        assert all(q["moon"]["phase"] for q in x["recent"])
    assert all(q["rank"] is None for x in f["skipped"].values() for q in x["days"])
    with con:                                                          # no weather for the coming week: no rank, still 7 days
        con.execute("DELETE FROM weather_forecast")
    bare = forecast.build(con, settings(d))["animals"]["deer_all"]["days"]
    assert len(bare) == 7 and {q["rank"] for q in bare} == {None} == {q["best"] for q in bare}


def test_no_location_a_far_north_winter_and_the_clock_change():
    r = make({"a": hours(range(40))}, {at(d, 7) for d in range(40)}, at(40), pl=NOWHERE)
    assert r["odds"]["morning"]["pct"] == 100 and r["odds"]["morning"]["start"][11:] == "06:00:00"
    assert O.NO_LIGHT in r["odds_note"] and "Settings" not in r["odds_note"]
    far = Place(1, "Far north", 85.0, -108.45, True)
    r = make({"a": hours(range(60, 100))}, set(), datetime(2026, 12, 28, 9), pl=far)
    assert not any(r["odds"].values()) and r["odds_reason"] and all(x["light_start"] is None for x in r["days"])
    n = 50                                                          # Nov 1: the clock goes back, and dawn with it
    r = make({"a": hours(range(n))}, {dawn(d, 5) for d in range(n)}, at(n))
    assert r["odds"]["morning"]["hits"] == 21


def test_junk_times_and_no_cameras():
    r = make({}, set(), at(0, 5))
    assert r["odds_reason"] == "No % yet: no photos." and r["odds_through"] is None and r["last_daylight"] is None
    junk = {datetime(1999, 1, 1), datetime(2999, 1, 1), dawn(3)}
    r = make({"a": hours(range(20)), "b": set()}, junk, at(20))
    assert r["odds"]["morning"]["hits"] == 1
    a = {}
    O.trim(a, 3), O.hide_visits(a)                                  # stored by an older version
    assert a == {}


def test_the_words():
    assert O.who("turkey", "Turkey") == "A turkey" and O.who("opossum", "Opossum") == "An opossum"
    assert O.who("buck", "Buck") == "Bucks" and O.who("any", "Any animal") == "Animals"


def test_the_wind_direction_is_fetched_and_never_needed(tmp_path, monkeypatch):
    con, s = db.init(tmp_path / "x.db"), settings(tmp_path, weather_enabled=True)
    times = [f"2026-12-27T{h:02d}:00" for h in range(24)]
    for way, want in (([200.0] * 24, 200.0), (None, None), (["x"] * 24, None), ([200.0] * 3, None)):
        asked = []

        def get(url, q):
            asked.append(q["hourly"])
            return {"time": times, **{k: [1.0] * 24 for k in weather.FC_VARS}, "wind_direction_10m": way}
        monkeypatch.setattr(weather, "_get", get)
        with con:
            con.execute("DELETE FROM meta WHERE key LIKE 'forecast_wx_fetched:%'")
        assert weather.update_forecast(con, s, "33.3,-108.5") and "wind_direction_10m" in asked[0]
        got = weather.forecast(con, "33.3,-108.5")
        assert len(got) == 24 and {x["wind_dir"] for x in got.values()} == {want}


def test_an_older_database_gets_the_column_and_fetches_again(tmp_path):
    con = db.init(tmp_path / "x.db")
    with con:
        drop_columns(con, "weather_forecast", "wind_dir")
        con.execute("INSERT INTO weather_forecast VALUES ('1,1', '2026-12-27T00:00', 40, 0, 1000, 0, 5, 'x')")
        db.set_meta(con, "forecast_wx_fetched:1,1", "2026-12-27T00:00:00")
        db.set_meta(con, "schema_version", "21")
    con.close()
    con = db.init(tmp_path / "x.db")
    assert con.execute("SELECT temp_f, wind_dir FROM weather_forecast").fetchall()[0][:] == (40, None)
    assert db.get_meta(con, "forecast_wx_fetched:1,1") is None and db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)


# ------------------------------------------------------------------ in the forecast and the API
def settings(d, **kw):
    return Settings(data_dir=d, tz="America/Denver", api_token="test-token",
                    **{"weather_enabled": False, "lat": 33.30, "lon": -108.45, **kw})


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


def test_every_animal_has_the_odds_without_weather_check_or_card(season):
    con, d = season
    with con:
        con.execute("DELETE FROM meta WHERE key = ?", (selfcheck.MODEL_META,))   # just upgraded: no check yet
    f = forecast.build(con, settings(d))
    assert f["animals"] and not f["animals"]["deer_all"]["show_pct"]
    for a in lists(f):
        check(a)
        assert len(a["days"]) == 7 and a["odds"]["morning"] and a["odds"]["evening"]
    per = {p["property_id"]: p["animals"]["deer_all"]["odds"] for p in f["properties"]}
    for k, x in f["animals"]["deer_all"]["odds"].items():
        assert x["pct"] == max(v[k]["pct"] for v in per.values() if v[k]) and x == per[x["property_id"]][k]
    # no location anywhere
    with con:
        con.execute("UPDATE properties SET lat = NULL, lon = NULL")
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")
    for a in lists(forecast.build(con, settings(d, lat=None, lon=None))):
        check(a)
        assert O.NO_LIGHT in a["odds_note"]


def test_the_visits_are_the_season_logs(season):
    """The same visits as the log, so neither the owner nor a guest reads something here that the log doesn't have."""
    con, d = season
    from chforecast import web
    s = settings(d)
    full = web.season(con, s, None)
    f = forecast.build(con, s)
    for g in ("deer_all", "buck"):
        log = {str(v[0])[:16].replace(" ", "T") for v in full["log"][g]}
        mine = {v["ts"][:16] for x in f["animals"][g]["recent"] for v in x["visits"]}
        assert mine and mine <= log
        assert f["animals"][g]["last_daylight"]["ts"][:16] in log


def test_one_property_of_several_without_a_location_is_said(season):
    con, d = season
    with con:
        con.execute("UPDATE properties SET lat = 33.3, lon = -108.45")
        con.execute("UPDATE properties SET lat = NULL, lon = NULL WHERE property_id = 2")
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")
    f = forecast.build(con, settings(d, lat=None, lon=None))
    assert "One property has no location" in f["animals"]["deer_all"]["odds_note"]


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
        assert len(a["days"]) == 7 and len(a["recent"]) == O.RECENT
    one = c.get("/api/v1/forecast?days=1", headers=admin).json()
    for a in lists(one):
        check(a)
        assert len(a["days"]) == 1 and len(a["recent"]) == O.RECENT and a["odds"]["morning"]
    cam = con.execute("SELECT camera FROM cameras ORDER BY camera LIMIT 1").fetchone()[0]
    want = forecast.build(con, s, [cam])
    for scopes in (["forecast"], ["forecast", "activity"]):
        key = c.post("/api/v1/share-keys", headers=admin, json={"label": "Neighbor", "scopes": scopes, "cameras": [cam]})
        assert key.status_code == 201, key.text
        r = c.get("/api/v1/forecast", headers={"Authorization": "Bearer " + key.json()["token"]})
        mine = r.json()
        for a in lists(mine):
            check(a)
            if "activity" not in scopes:                        # no season log: no visit's time anywhere
                assert a["recent"] == [] and a["last_daylight"] is None and a["by_hour"]
        a, b = mine["animals"]["deer_all"], want["animals"]["deer_all"]
        assert a["odds"] == b["odds"] and "Settings" not in json.dumps([a["odds_note"], a["odds_reason"]])
        if "activity" in scopes:
            assert a["recent"] == b["recent"] and a["last_daylight"] == b["last_daylight"]
            assert {v["property_id"] for x in a["recent"] for v in x["visits"]} == {want["properties"][0]["property_id"]}
        assert '"lat"' not in r.text and cam not in json.dumps([x for y in lists(mine) for x in (y["odds"], y["recent"])])
    # a forecast stored by an older version has no odds: served as it is until it's rebuilt
    old = forecast.build(con, s)
    for a in lists(old):
        for k in ("odds", "odds_note", "odds_reason", "odds_through", "by_hour", "recent", "last_daylight", "days"):
            a.pop(k)
    with con:
        con.execute("DELETE FROM forecasts")
        forecast._store(con, "", old)
    r = c.get("/api/v1/forecast?days=3", headers=admin)
    assert r.status_code == 200 and "odds" not in r.json()["animals"]["deer_all"]


def test_it_costs_little(season, monkeypatch):
    con, d = season
    s = settings(d)
    spent, inner = [0.0], forecast.day_odds

    def timed(*a):
        t = time.process_time()
        try:
            return inner(*a)
        finally:
            spent[0] += time.process_time() - t
    forecast.build(con, s)
    monkeypatch.setattr(forecast, "day_odds", timed)
    t0 = time.process_time()
    forecast.build(con, s)
    assert spent[0] < 0.5 * (time.process_time() - t0) + 0.2
