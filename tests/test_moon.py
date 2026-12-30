"""The moon: where it is and when (astro.py), that it moves the forecast's best times when the photos say so, and the
"Moon and weather" counts (conditions.py)."""
import functools
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from chforecast import astro, conditions as C, fcmodel as M, odds, selfcheck

LAT, LON, DENVER = 33.30, -108.45, ZoneInfo("America/Denver")


def test_the_moons_times_match_an_almanac_library():
    # from suncalc 2.1 (another method), made-up place; within 5 minutes
    for d, want in {date(2026, 12, 24): ("00:29", "13:02", "18:05", "08:04"), date(2026, 12, 27): (None, None, "21:45", "10:16")}.items():
        got = astro.moon_times(d, LAT, LON, DENVER)
        for k, w in zip(("overhead", "underfoot", "rise", "set"), want):
            if w:
                t = datetime.combine(d, datetime.strptime(w, "%H:%M").time())
                assert abs(got[k] - t) <= timedelta(minutes=5), (d, k, got[k])


def test_about_50_minutes_later_each_day_also_over_the_clock_change_and_far_north():
    last, none = None, 0
    for i in range(120):                                             # over the November clock change
        d = date(2026, 9, 1) + timedelta(days=i)
        t = astro.moon_times(d, LAT, LON, DENVER)
        assert all(x is None or x.date() == d for x in t.values())
        if t["overhead"] is None:
            none += 1
            continue
        u = t["overhead"].replace(tzinfo=DENVER).timestamp()
        if last:
            assert 24.6 < (u - last) / 3600 < 25.3
        last = u
    assert 3 <= none <= 5                                            # about once a cycle a day has none
    far = [astro.moon_times(date(2026, 12, 1) + timedelta(days=i), 78.0, 15.0, ZoneInfo("Arctic/Longyearbyen")) for i in range(28)]
    assert any(x["rise"] is None and x["set"] is None for x in far) and all(x["overhead"] or x["underfoot"] for x in far)


def test_where_the_moon_is_in_an_hour():
    spot = functools.partial(astro.moon_spot, lat=LAT, lon=LON, zone=DENVER)
    assert spot(datetime(2026, 12, 24, 0)) == "Overhead" and spot(datetime(2026, 12, 24, 12)) == "Underfoot"
    assert spot(datetime(2026, 12, 24, 8)) == "Rising or setting" and spot(datetime(2026, 12, 24, 4)) == "In between"
    assert astro.moon_spot(datetime(2026, 12, 24, 4), None, None, DENVER) is None
    none = odds.moon(date(2026, 12, 24), SimpleNamespace(has_location=False, lat=None, lon=None), DENVER)
    assert none == {"phase": "Full", "overhead": None, "underfoot": None, "rise": None, "set": None}


def fake(days, chance, seed=1):
    """One property's camera hours, and a visit in each with chance(row, hour)."""
    rng = np.random.default_rng(seed)
    act = [datetime(2026, 8, 1) + timedelta(hours=i) for i in range(24 * days)]
    rows = [{"block": f"{h.hour // 2 * 2:02d}", "light": "Day", "temp": "50s", "since": None, "prop": 1,
             "moon": astro.moon_bucket(h.date()), "moonpos": astro.moon_spot(h, LAT, LON, DENVER)} for h in act]
    y = np.array([float(rng.uniform() < chance(r, h)) for r, h in zip(rows, act)])
    b = SimpleNamespace(pl=SimpleNamespace(property_id=1), act=act, rows=rows, shoot=[7 <= h.hour < 18 for h in act],
                        rec={h: {"cloud_pct": 10, "precip_in": 0, "temp_f": 55, "wind_mph": 12 if h.day % 2 else 2} for h in act}, dup_hours=set())
    return b, y


def test_the_model_learns_the_moon_from_the_photos():
    b, y = fake(120, lambda r, h: 0.5 if r["moonpos"] == "Overhead" else 0.1)
    cols = M.columns(M.toggled(M.DEFAULT, "moonpos"), {1})
    w, _ = M.fit(M.encode(b.rows, cols), y, 0.5)
    at = {v: w[cols.index(("moonpos", v))] for v in astro.MOON_SPOTS}
    assert at["Overhead"] > 1 + max(at[v] for v in astro.MOON_SPOTS[1:])
    b, y = fake(120, lambda r, h: 0.2)                                  # deer that don't care: next to nothing
    w, _ = M.fit(M.encode(b.rows, cols), y, 0.5)
    at = [w[cols.index(("moonpos", v))] for v in astro.MOON_SPOTS]
    assert max(at) - min(at) < 0.5


def levels(out, f):
    return {x["value"]: x for x in next(q for q in out["factors"] if q["factor"] == f)["levels"]}


def test_a_real_moon_effect_is_called_clear_and_the_counts_are_plain():
    b, y = fake(150, lambda r, h: 0.45 if r["moonpos"] == "Overhead" else 0.15)
    out = C.Hours([b]).examine(y)
    json.dumps(out, allow_nan=False)
    m = levels(out, "moonpos")
    assert m["Overhead"]["clear"] and m["Overhead"]["ratio"] > 1.5
    mine = [i for i, r in enumerate(b.rows) if r["moonpos"] == "Overhead"]
    assert (m["Overhead"]["hits"], m["Overhead"]["hours"]) == (int(y[mine].sum()), len(mine))
    assert m["Overhead"]["daylight_hits"] == sum(int(y[i]) for i in mine if b.shoot[i])
    assert {f["factor"] for f in out["factors"]} == {"moonpos", "moon", "wind"}      # one temperature, one sky: nothing to compare


def test_the_hour_of_the_day_and_luck_are_not_called_moon_or_weather():
    clear = total = 0
    for seed in range(12):                                              # deer by the clock only
        b, y = fake(100, lambda r, h: 0.4 if h.hour in (6, 7, 17, 18) else 0.05, seed)
        for f in C.Hours([b]).examine(y)["factors"]:
            clear, total = clear + sum(x["clear"] for x in f["levels"]), total + len(f["levels"])
    assert clear <= 0.05 * total


def test_few_moon_cycles_are_never_clear_and_no_visits_is_none():
    b, y = fake(75, lambda r, h: 0.5 if r["moon"] == "Full" else 0.05)     # under 3 cycles, however strong
    assert not any(x["clear"] for x in levels(C.Hours([b]).examine(y), "moon").values())
    assert C.Hours([b]).examine(np.zeros(len(y))) is None
    b.dup_hours = set(b.act)                                            # every hour a copy of another property's
    assert C.Hours([b]).examine(y) is None and C.Hours([]).examine([]) is None


def test_a_check_from_before_the_moon_runs_again():
    assert selfcheck.MODEL_VERSION >= 7 and selfcheck.group_model(None, "deer_all")["config"] is M.DEFAULT
