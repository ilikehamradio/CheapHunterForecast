"""The card's past record: the big number counts the last 4 weeks, the whole season is beside it in small print.
Every date, camera and count here is made up."""
import json
import shutil
from datetime import datetime, timedelta

import pytest

from chforecast import db, forecast
from chforecast.config import Settings
from tests.test_forecast_accuracy import _prop, _ran, demo  # noqa: F401

FIELDS = {"record_hits", "record_sits", "record_basis", "record_reason", "record_period", "record_through",
          "season_hits", "season_sits", "season_basis"}
SIT = datetime(2026, 12, 20, 6)


def at(day, hour=7):
    return datetime(2026, 9, 1) + timedelta(days=day, hours=hour)


def rec(p, seen, h0=SIT):
    r = forecast.past_record(p, set(seen), h0)
    assert set(r) == FIELDS
    # one of three shapes, never a mix: recent, season, or no record with the reason
    if r["record_period"] is None:
        assert r["record_hits"] is None and r["record_sits"] is None and r["record_basis"] is None
        assert r["record_through"] is None and r["record_reason"]
    else:
        assert r["record_reason"] is None and r["record_basis"] and 0 <= r["record_hits"] <= r["record_sits"]
        assert datetime.fromisoformat(r["record_through"]).date() < h0.date()
        assert ("in the 4 weeks through" in r["record_basis"]) == (r["record_period"] == "recent")
    if r["season_sits"] is None:
        assert r["season_hits"] is None and r["season_basis"] is None
    else:
        assert 0 <= r["season_hits"] <= r["season_sits"] and r["season_sits"] >= forecast.RECORD_MIN_SITS
    return r


def test_the_headline_is_the_last_four_weeks_and_the_season_is_beside_it():
    """The owner's case: a busy rut early on, quiet since. 110 days of photos up to the day before the sit."""
    p = _ran(110, start=datetime(2026, 9, 1))
    seen = [at(d) for d in range(20, 66)] + [at(100), at(105)]            # 46 days in the rut, 2 in the last 4 weeks
    r = rec(p, seen)
    assert (r["record_hits"], r["record_sits"], r["record_period"]) == (2, 28, "recent")
    assert (r["season_hits"], r["season_sits"]) == (48, 110)
    assert r["record_through"] == "2026-12-19"
    assert r["record_basis"] == "Seen on 2 of the 28 days your cameras ran 6–8 AM in the 4 weeks through Dec 19."
    assert r["season_basis"] == "This season: 48 of 110 days."


def test_an_unpulled_card_ends_the_four_weeks_at_its_last_photo_and_adds_no_empty_days():
    p = _ran(110, start=datetime(2026, 9, 1))
    seen = [at(d) for d in range(60, 90, 3)]
    p.until = at(89, 19)                                                  # the busy camera's card: last photo day 89
    r = rec(p, seen)
    # days 90-109 (another camera ran, the busy one's visits are still on its card) are not "no deer" days
    assert r["record_through"] == "2026-11-29" and r["record_sits"] == 28 and r["record_period"] == "recent"
    assert r["record_hits"] == sum(1 for d in range(62, 90) if d % 3 == 0)
    assert "through Nov 29" in r["record_basis"]
    assert r["season_sits"] == 90
    p.until = at(60, 19)                                                  # too long ago to be "the last 4 weeks"
    r = rec(p, seen)
    assert r["record_period"] == "season" and r["record_sits"] == 61 and "4 weeks" not in r["record_basis"]
    assert r["record_basis"].endswith("this season, through Oct 31.")


def test_all_cameras_stopped():
    p = _ran(40, start=datetime(2026, 9, 1))                              # nothing since Oct 10
    r = rec(p, [at(3), at(30)])
    assert r["record_period"] == "season" and (r["record_hits"], r["record_sits"]) == (2, 40)
    assert r["record_through"] == "2026-10-10"
    r = rec(p, [at(3), at(30)], h0=datetime(2026, 10, 20, 6))             # 10 days after they stopped: still recent
    assert r["record_period"] == "recent" and r["record_sits"] == 28 and r["record_through"] == "2026-10-10"


@pytest.mark.parametrize("days, period, sits", [(0, None, None), (1, None, None), (2, None, None), (3, "season", 3),
                                                (6, "season", 6), (7, "recent", 7), (27, "recent", 27),
                                                (28, "recent", 28), (29, "recent", 28)])
def test_the_start_of_a_season(days, period, sits):
    p = _ran(days, start=SIT.replace(hour=0) - timedelta(days=days))
    r = rec(p, [])
    assert (r["record_period"], r["record_sits"]) == (period, sits)
    if period is None:
        assert r["record_reason"].startswith(f"Only {days} past day")
    else:
        assert r["record_hits"] == 0 and r["season_sits"] == days


def test_too_few_recent_days_fall_back_to_the_season_and_say_so():
    p = _ran(60, start=datetime(2026, 9, 1))                              # ran Sep 1 - Oct 30 ...
    p.act += [SIT.replace(hour=h) - timedelta(days=d) for d in (1, 2, 3) for h in range(5, 20)]   # ... and 3 days now
    r = rec(p, [at(5)])
    assert r["record_period"] == "season" and r["record_sits"] == 63 and r["season_sits"] == 63
    assert r["record_basis"] == "Seen on 1 of the 63 past days your cameras ran 6–8 AM this season, through Dec 19."


@pytest.mark.parametrize("rut", [(9, 20), (11, 15), (12, 18), (2, 1)])         # the sit outside, after and in the rut
@pytest.mark.parametrize("ran, period", [(110, "recent"), (60, "season")])
def test_the_season_count_is_the_same_with_and_without_a_rut_date(ran, period, rut):
    p = _ran(ran, start=datetime(2026, 9, 1))
    seen = [at(d) for d in range(10, ran, 2)]
    p.dates = {"rut": None, "opener": None}
    without = rec(p, seen)
    p.dates = {"rut": rut, "opener": None}
    assert rec(p, seen) == without                                        # the counts and every word
    assert without["record_period"] == period
    assert (without["season_hits"], without["season_sits"]) == (len(seen), ran)
    assert without["season_basis"] == f"This season: {len(seen)} of {ran} days."


@pytest.mark.parametrize("h0", [datetime(2026, 11, 1, 1), datetime(2027, 3, 14, 1), datetime(2027, 3, 14, 2),
                                datetime(2026, 12, 31, 23), datetime(2027, 1, 1, 0)])
def test_clock_changes_midnight_and_the_year_end_dont_break_it(h0):
    p = _ran(60, start=h0.replace(hour=0) - timedelta(days=60), hours=range(24))
    r = rec(p, [h0 - timedelta(days=d) for d in (1, 2, 9)], h0=h0)
    if h0.hour == 23:                                                     # a sit that would run past midnight
        assert r["record_period"] is None
    else:
        assert (r["record_hits"], r["record_sits"], r["record_period"]) == (3, 28, "recent")


def test_junk_and_empty():
    assert rec(_prop(), [])["record_reason"].startswith("Only 0 past days")
    p = _ran(30, start=SIT.replace(hour=0) - timedelta(days=30))
    r = rec(p, [None, "words", 7, datetime(1900, 1, 1), datetime(2999, 1, 1), SIT + timedelta(days=3)])
    assert (r["record_hits"], r["record_sits"]) == (0, 28)                # nothing that isn't a real past start counts
    p.until = datetime(1900, 1, 1)                                        # a nonsense cutoff: nothing counts
    assert rec(p, [])["record_period"] is None
    p.until = None
    p.act = p.act + p.act                                                 # the same hours twice
    assert rec(p, [])["record_sits"] == 28


def test_shared_views_and_a_selection_of_cameras_follow_the_same_rule(demo, tmp_path):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False)
    cams = sorted(r[0] for r in con.execute("SELECT camera FROM cameras"))
    n = 0
    for sel in (None, {cams[0]}, set(cams[:2])):
        for f in (forecast.build(con, s, cameras=sel), forecast.for_guest(forecast.build(con, s, cameras=sel))):
            json.dumps(f)
            wins = [w for a in f["animals"].values() for w in a["windows"]]
            wins += [w for pr in f["properties"] for a in pr["animals"].values() for w in a["windows"]]
            for w in wins:
                n += 1
                assert FIELDS <= set(w)
                assert w["record_period"] in ("recent", "season", None)
                assert (w["record_period"] is None) == (w["record_sits"] is None) == (w["record_reason"] is not None)
                if w["record_period"] == "recent":
                    assert w["record_sits"] >= forecast.RECORD_MIN_RECENT and w["record_sits"] <= forecast.RECORD_DAYS
                    assert "4 weeks through" in w["record_basis"]
                if w["season_sits"] is not None and w["record_period"] == "recent":
                    assert w["record_sits"] <= max(w["season_sits"], forecast.RECORD_DAYS)
                assert w["headline"] == ("pct" if w["pct"] is not None else "record" if w["record_sits"] else "reason")
    assert n
