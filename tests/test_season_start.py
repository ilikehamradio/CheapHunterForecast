"""What "this season" is: July 1 to June 30 (fcmodel.season_start), the same everywhere it's said. Photos of earlier
seasons stay in the season log and the calendar. One season's photos count as they always did. All made up."""
import json
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from chforecast import clock, db, fcmodel, forecast, pipeline, web
from chforecast.config import Settings
from tests.test_forecast_accuracy import _ran, demo  # noqa: F401

ISO = "%Y-%m-%dT%H:%M:%S"
NODE = shutil.which("node")


@pytest.fixture
def now(monkeypatch):
    def at(t):
        monkeypatch.setattr(clock, "now", lambda zone=None: t.replace(tzinfo=zone) if zone else t)
    at(datetime(2026, 12, 20, 12))
    return at


@pytest.mark.parametrize("newest, opener, want", [
    ("2026-12-20", "", "2026-07-01"), ("2026-07-01", "", "2026-07-01"), ("2026-06-30", "", "2025-07-01"),
    ("2026-02-28", "", "2025-07-01"), ("2026-12-20", "11-14", "2026-07-01"), ("2026-12-20", "01-15", "2026-07-01"),
    ("2026-12-20", "04-01", "2026-04-01"), ("2026-03-31", "04-01", "2025-04-01"), ("2026-12-20", "junk", "2026-07-01"),
    ("2099-01-01", "", "2026-07-01")])                     # a camera's clock years ahead: today's season
def test_when_a_season_starts(now, newest, opener, want):
    s = Settings(source="local:/nowhere", tz="America/Denver", season_opener=opener)
    assert fcmodel.season_start(s, date.fromisoformat(newest)).isoformat() == want


def server(tmp_path, days, name="a"):
    """Deer twice a day (a raccoon only in the first ten days) on these days."""
    s = Settings(data_dir=tmp_path / name, source="local:/nowhere", lat=33.30, lon=-108.45, tz="America/Denver",
                 weather_enabled=False, api_token="test-token")
    con = db.init(s.db_path)
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('creek', 'Creek', '2024-01-01T00:00:00')")
        for i, d in enumerate(days):
            for h, lab in ((7, "doe"), (18, "buck" if d.day % 3 == 0 else "doe"), *(((2, "raccoon"),) if i < 10 else ())):
                t = datetime.combine(d, datetime.min.time()) + timedelta(hours=h, minutes=d.day)
                pid = con.execute("INSERT INTO photos (path, size, status, camera, ts, queued_at, processed_at) VALUES "
                                  "(?, 1, 'done', 'creek', ?, '', '')", (f"creek/{t:{ISO}}.jpg", t.strftime(ISO))).lastrowid
                pipeline.insert_sightings(con, pid, t, "creek", False, [(lab, 1, 0.9, 0.8, "model")], s)
    return con, s


def span(a, b):
    a, b = date.fromisoformat(a), date.fromisoformat(b)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


NEW, OLD = span("2026-09-01", "2026-12-19"), span("2025-09-01", "2025-12-30")


def test_two_years_of_photos_count_this_season_only_and_the_log_keeps_both(tmp_path, now):
    con, s = server(tmp_path, OLD + NEW)
    both = web.season(con, s)
    con1, s1 = server(tmp_path, NEW, "b")
    one = web.season(con1, s1)
    assert both["season_start"] == one["season_start"] == "2026-07-01"
    # the raccoon came in the first ten days of all: last season here, so no row of its own this season
    rows = lambda x: {r["group"]: r for r in x["summary"] if r["group"] != "raccoon"}
    assert rows(both) == rows(one) and "raccoon" not in {r["group"] for r in both["summary"]}
    assert both["tod"]["raccoon"] == [0] * 24
    assert {g: both["tod"][g] for g in ("deer_all", "buck", "doe")} == {g: one["tod"][g] for g in ("deer_all", "buck", "doe")}
    assert both["tiles"]["camera_days"] == one["tiles"]["camera_days"] == len(NEW)
    assert both["tiles"]["deer_all"] == one["tiles"]["deer_all"] == 2 * len(NEW)
    assert both["tiles"]["photos"] == 2 * len(NEW) and both["tiles"]["visits"] == 2 * len(NEW)
    # the log, the calendar's days and the first photo are all there
    assert both["first"] == "2025-09-01" and len(both["log"]["raccoon"]) == 10
    assert len(both["log"]["deer_all"]) == 2 * len(OLD + NEW) and both["days"]["2025-10-01"][0] == 24
    # the forecast's cards say "this season" and "the whole season" too
    a, b = (forecast.build(c, x, None)["animals"]["deer_all"] for c, x in ((con, s), (con1, s1)))
    assert (a["visits"], a["season_per_day"]) == (b["visits"], b["season_per_day"]) == (2 * len(NEW), 2.0)
    assert a["recent_per_day"] == b["recent_per_day"]


def test_one_season_counts_as_it_did(tmp_path, now, monkeypatch):
    con, s = server(tmp_path, NEW)
    got = web.season(con, s)
    monkeypatch.setattr(fcmodel, "season_start", lambda s, newest: date(1970, 1, 1))     # no start: every photo
    was = web.season(con, s)
    assert was.pop("season_start") != got.pop("season_start") and json.dumps(got) == json.dumps(was)


def test_between_seasons_the_last_one_is_still_shown(tmp_path, now):
    """Mid July, cameras not out yet: the newest photo's season, not an empty page; the first new photo starts the next."""
    con, s = server(tmp_path, OLD)
    now(datetime(2026, 7, 15, 12))
    got = web.season(con, s)
    assert got["season_start"] == "2025-07-01" and got["tiles"]["deer_all"] == 2 * len(OLD)
    with con:                                    # a camera whose clock is years ahead doesn't start one either
        con.execute("INSERT INTO photos (path, size, status, camera, ts, queued_at) VALUES ('creek/x.jpg', 1, 'done', "
                    "'creek', '2099-01-01T00:00:00', '')")
    assert web.season(con, s)["season_start"] == "2025-07-01"


def test_a_sit_s_season_record_starts_with_the_season():
    p = _ran(500, start=datetime(2025, 8, 1))
    seen = {datetime(2025, 8, 1, 7) + timedelta(days=d) for d in range(500)}
    sit = datetime(2026, 12, 14, 6)
    r = forecast.past_record(p, seen, sit, since=date(2026, 7, 1))
    assert (r["season_hits"], r["season_sits"]) == ((datetime(2026, 12, 13) - datetime(2026, 7, 1)).days + 1,) * 2
    every = forecast.past_record(p, seen, sit)
    assert every["season_sits"] == 500 and {k: v for k, v in every.items() if "season" not in k} == \
        {k: v for k, v in r.items() if "season" not in k}


@pytest.mark.skipif(NODE is None, reason="needs node")
def test_whole_season_in_the_log_starts_with_it_and_custom_goes_back_further():
    js = Path(web.__file__).parent / "webapp" / "plain.js"
    code = ("globalThis.window = globalThis; require(" + json.dumps(str(js)) + "); const R = window.chfPlain.RANGE, "
            "a = ['2026-11-16', '2025-09-01', '2026-11-16'];"
            "console.log(JSON.stringify([R.rangeSpan('season', ...a, null, '2026-07-01'), R.rangeSpan('season', ...a),"
            " R.rangeSpan('season', a[0], '2026-09-01', a[2], null, '2026-07-01'),"
            " R.rangeSpan('custom', ...a, {from: '2025-10-01', to: '2025-10-05'}, '2026-07-01')]))")
    out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, check=True).stdout
    assert [x["from"] for x in json.loads(out)] == ["2026-07-01", "2025-09-01", "2026-09-01", "2025-10-01"]


def test_a_photo_dated_2099_doesn_t_make_the_hours_a_camera_ran_slow():
    """The hours are walked one by one, but not the 73 years between the last photo and that one."""
    ts = [datetime(2026, 11, 1, 6) + timedelta(hours=5 * i) for i in range(200)]
    n = [0]

    class T(datetime):
        def __add__(self, o):
            n[0] += 1
            r = datetime.__add__(self, o)
            return T(r.year, r.month, r.day, r.hour, r.minute, r.second)
    far = [T(*t.timetuple()[:6]) for t in [*ts, datetime(2099, 1, 1, 6)]]
    assert fcmodel.active_hours(far) == fcmodel.active_hours(ts) + [datetime(2099, 1, 1, 6)] and n[0] < 3000
