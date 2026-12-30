"""The made-up demo season and the tests that use it never depend on the day they run: tools/demo_db.py --now builds
it as if it were a given moment, and chforecast.clock pins the forecast's and the self-check's clock to the same one.
Every date here is made up."""
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from chforecast import clock, db, forecast, selfcheck
from chforecast.config import Settings
from tests.conftest import DEMO_NOW, DEMO_TZ, sorter_tested

ROOT = Path(__file__).resolve().parent.parent
ZONE = ZoneInfo(DEMO_TZ)
# month ends, the hours around both clock changes, the year's end and start, a leap day, and the day whose demo
# first failed the latest-weeks guard (the reason this file exists)
MOMENTS = ["2026-10-31T23:30", "2026-11-01T01:30", "2026-11-30T12:00", "2026-12-26T03:40", "2026-12-31T23:59",
           "2027-01-01T00:05", "2027-03-14T03:30", "2028-02-29T08:00"]


def build(d, *more, days="60"):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "demo_db.py"), str(d), "--fake", "--days", days, *more],
                          capture_output=True, text=True, timeout=600)


def settings(d):
    return Settings(data_dir=d, tz=DEMO_TZ, lat=33.30, lon=-108.45, weather_enabled=False)


@pytest.fixture
def pin():
    def at(text):
        clock.pin(datetime.fromisoformat(text).replace(tzinfo=ZONE))
    yield at
    clock.pin(None)


def stored(d):
    con = db.connect(d / "forecast.db")
    m = selfcheck.load(con)
    photos = con.execute("SELECT count(*), min(ts), max(ts) FROM photos WHERE status = 'done'").fetchone()
    return con, m, photos


@pytest.mark.parametrize("moment", MOMENTS)
def test_the_demo_holds_together_whatever_day_it_is_built_for(moment, tmp_path, pin):
    """What must be true on every date. Whether a date's made-up season passes the self-check is the check's own
    business (no limit is loosened for it): the payload only has to agree with whatever the check found."""
    r = build(tmp_path, "--now", moment)
    assert r.returncode == 0, r.stderr
    pin(moment)
    con, m, (n, first, last) = stored(tmp_path)
    now = datetime.fromisoformat(moment)
    assert n > 500 and datetime.fromisoformat(last) <= now                       # nothing dated after "now"
    assert now - datetime.fromisoformat(last) < timedelta(days=2)                # and the season runs up to it
    assert timedelta(days=58) <= now - datetime.fromisoformat(first) <= timedelta(days=61)
    assert m and m["version"] == selfcheck.MODEL_VERSION and "deer_all" in m["groups"]
    s = settings(tmp_path)
    sorter_tested(tmp_path)
    assert not selfcheck.due(con, s=s)                                           # checked "today", by the same clock
    fc = forecast.build(con, s)
    assert not fc["location_missing"] and not fc["self_check"].get("pending")
    assert fc["properties"]
    first_hour = None
    for pr in fc["properties"]:                                                  # the coming week, from "now" on
        hours = [datetime.fromisoformat(h["ts"]) for h in pr["hours"]]
        assert len(hours) >= 6 * 24 and hours == sorted(hours), pr["name"]
        assert len(set(hours)) == len(hours), pr["name"]
        assert timedelta(0) <= hours[0] - now.replace(minute=0) <= timedelta(hours=2), pr["name"]
        assert hours[-1] - hours[0] <= timedelta(days=8), pr["name"]
        first_hour = min(first_hour or hours[0], hours[0])
    for name, a in fc["animals"].items():
        shown = m["groups"].get(name, {}).get("show_pct") is True
        assert a["show_pct"] is shown, name
        assert (a["pct_reason"] is None) is shown, (name, a["pct_reason"])
        assert a["pct_reason"] in (None, "more_weeks", "not_reliable"), (name, a["pct_reason"])
        for w in a["windows"]:
            assert (w.get("pct") is not None) is shown, (name, w)
            assert datetime.fromisoformat(w["start"]) >= first_hour, (name, w)


def test_the_same_moment_builds_the_same_season_twice(tmp_path, pin):
    out = []
    for d in ("a", "b"):
        r = build(tmp_path / d, "--now", DEMO_NOW)
        assert r.returncode == 0, r.stderr
        con, m, photos = stored(tmp_path / d)
        visits = con.execute("SELECT count(*), min(start_ts), max(end_ts) FROM visits").fetchone()
        for k in ("seconds", "checked_at", "checked_utc"):
            m.pop(k, None)
        out.append((tuple(photos), tuple(visits), json.dumps(m, sort_keys=True)))
    assert out[0] == out[1]


def test_without_now_the_demo_is_built_for_today_as_before(tmp_path):
    r = build(tmp_path, days="20")
    assert r.returncode == 0, r.stderr
    con, m, (n, first, last) = stored(tmp_path)
    now = datetime.now(ZONE).replace(tzinfo=None)
    assert n and timedelta(0) <= now - datetime.fromisoformat(last) < timedelta(days=2)
    assert abs(datetime.fromisoformat(m["checked_utc"]) - datetime.now(timezone.utc)) < timedelta(minutes=10)


@pytest.mark.parametrize("junk", ["banana", "2026-13-45", "", "25/12/2026", "12:00"])
def test_a_junk_now_is_turned_down_in_plain_words(junk, tmp_path):
    r = build(tmp_path, "--now", junk) if junk else build(tmp_path, "--now=")
    if not junk:                                  # an empty --now is no --now
        assert r.returncode == 0, r.stderr
        return
    assert r.returncode == 2 and "isn't a date and time like" in r.stderr and "Traceback" not in r.stderr
    assert not (tmp_path / "forecast.db").exists()


def test_now_takes_its_own_offset(tmp_path):
    r = build(tmp_path, "--now", "2026-11-20T16:00+00:00", days="20")
    assert r.returncode == 0, r.stderr
    last = stored(tmp_path)[2][2]
    assert "2026-11-18" < last <= "2026-11-20T09:00:00"            # 16:00 UTC is 09:00 in the demo's zone


def test_the_clock_runs_unless_pinned_and_a_pin_needs_its_zone(pin):
    assert clock.pinned() is None
    assert abs(clock.now() - datetime.now()) < timedelta(seconds=5)
    assert abs(clock.now(timezone.utc) - datetime.now(timezone.utc)) < timedelta(seconds=5)
    with pytest.raises(ValueError):
        clock.pin(datetime(2026, 11, 1, 1, 30))
    assert clock.pinned() is None
    pin("2026-11-01T01:30")                      # the hour the clocks go back: the first 01:30
    assert clock.now(ZONE).replace(tzinfo=None) == datetime(2026, 11, 1, 1, 30)
    assert clock.now(timezone.utc) == datetime(2026, 11, 1, 7, 30, tzinfo=timezone.utc)
    assert clock.now(ZoneInfo("Pacific/Kiritimati")).replace(tzinfo=None) == datetime(2026, 11, 1, 21, 30)
    assert clock.now().tzinfo is None
    assert db.now_local(ZONE) == "2026-11-01T01:30:00"
    clock.pin(None)
    assert clock.pinned() is None
