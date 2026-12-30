"""When an animal came (activity.py), what the owner can log about a camera's card, signal and the feeder (events.py), and what the
coverage says about each camera and spot. Made-up data; nothing leaves the tests."""
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from chforecast import activity, auditfile, clock, coverage, db, events, fcmodel as M, merge
from chforecast.api import create_app
from chforecast.config import Settings

H = {"Authorization": "Bearer test-token"}
T0 = datetime(2026, 9, 7)                     # a Monday
DAY3 = timedelta(hours=72)


def h(n, t0=T0):
    return t0 + timedelta(hours=n)


class Farm:
    """A database with cameras, photos and what was logged, made hour by hour from t0."""

    def __init__(self, tmp_path, monkeypatch, now, t0=T0, tz="America/Denver"):
        self.con, self.t0, self.n = db.init(tmp_path / "x.db"), t0, 0
        self.s = Settings(data_dir=tmp_path, tz=tz, lat=40.0, lon=-100.0, weather_enabled=False, api_token="test-token")
        self.at(now, monkeypatch)

    def at(self, now, monkeypatch):
        t = now if isinstance(now, datetime) else h(now, self.t0)
        monkeypatch.setattr(clock, "now", lambda z=None: t.replace(tzinfo=z))

    def cam(self, c, pid=1, group=None, name=None):
        with self.con as con:
            con.execute("INSERT INTO cameras (camera, name, property_id, view_group, created_at) VALUES (?, ?, ?, ?, 'x')", (c, name or c.title(), pid, group))

    def photo(self, c, t, label=None, got=None, read=None, light="Day"):
        t = t if isinstance(t, datetime) else h(t, self.t0) + timedelta(minutes=5)
        got = got or t
        self.n += 1
        with self.con as con:
            con.execute("INSERT INTO photos (photo_id, path, size, status, camera, cam_time, ts, ir, persons, queued_at, processed_at) VALUES "
                        "(?, ?, 1, 'done', ?, ?, ?, 0, 0, ?, ?)", (self.n, f"{c}/{self.n}.jpg", c, t.isoformat(), t.isoformat(), got.isoformat(),
                                                                  (read or got).isoformat()))
            if label:
                con.execute("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, light, moon) "
                            "VALUES (?, ?, ?, ?, 1, .9, .9, 'model', ?, 'New')", (self.n, t.isoformat(), c, label, light))

    def log(self, kind, t, c=None, pid=1):
        with self.con as con:
            con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (?, ?, ?, ?)",
                        (pid, (t if isinstance(t, datetime) else h(t, self.t0)).isoformat(), c, kind))

    def imported(self, i, src, c, n, a, b=None, state="done", skipped=0):
        with self.con as con:
            con.execute("INSERT INTO imports (import_id, source, state, camera, files_done, files_skipped, started_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (i, src, state, c, n, skipped, a, b or a))

    def act(self, *a, **k):
        x = activity.build(self.con, self.s, *a, **k)
        json.dumps(x)
        return x

    def cov(self):
        x = coverage.build(self.con, self.s)
        json.dumps(x)
        return x


@pytest.fixture
def farm(tmp_path, monkeypatch):
    return lambda now, **k: Farm(tmp_path, monkeypatch, now, **k)


# ------------------------------------------------------------------ what was logged
def test_a_photo_between_two_stops_makes_two_outages():
    assert events.outages([(h(5), "off"), (h(50), "off")], [h(9), h(40)]) == [(h(5), h(9)), (h(50), None)]
    assert events.outages([(h(5), "off"), (h(50), "removed"), (h(60), "on")], [h(9), h(40)]) == [(h(5), h(9)), (h(50), h(60))]


def test_a_lost_signal_ends_with_the_next_photo_or_on():
    assert events.stretches([(h(5), "signal")], [h(1)]) == [(h(5), None, "signal")]
    assert events.stretches([(h(5), "signal")], [h(1), h(30)]) == [(h(5), h(30), "signal")]
    assert events.stretches([(h(5), "signal"), (h(20), "on")], [h(1)]) == [(h(5), h(20), "signal")]
    assert events.stretches([(h(5), "signal"), (h(20), "off")], [h(1)]) == [(h(5), h(20), "signal"), (h(20), None, "off")]
    assert events.stretches([(h(5), "off"), (h(20), "signal")], [h(1)]) == [(h(5), None, "off")]
    assert events.STOPS == ("off", "removed") and {"signal", "awaiting"} <= set(events.KINDS) and "feeder" not in events.KINDS


def test_a_card_is_awaited_until_a_later_photo_or_a_start_or_stop():
    wait = [(h(50), "awaiting")]
    assert events.awaiting(wait, [h(1), h(40)]) == h(50) and events.awaiting(wait, []) == h(50)
    assert events.awaiting(wait, [h(1), h(51)]) is None
    assert events.stretches(wait, [h(1), h(40)]) == [(h(40), None, "card")] and events.stretches(wait, [h(51)]) == []
    for kind in ("on", "installed", "removed", "off"):
        assert events.awaiting([*wait, (h(60), kind)], [h(40)]) is None
    for kind in ("moved", "signal"):
        assert events.awaiting([*wait, (h(60), kind)], [h(40)]) == h(50)
    assert events.awaiting([(h(2), "awaiting"), *wait], [h(1), h(40)]) == h(50)           # the first one's card came in


def test_hours_with_photos_in_them_always_stay():
    assert events.without([h(5), h(6)], [(h(5), None)], [h(5) + timedelta(seconds=30)]) == [h(5)]
    assert events.without([h(5), h(6)], [(h(5), None)]) == []


# ------------------------------------------------------------------ the coverage
def test_an_awaited_card_and_its_photos_coming_in(farm):
    f = farm(100)
    f.cam("card")
    for x in range(0, 80, 5):
        f.photo("card", x)
    f.log("awaiting", 90, "card")
    c = f.cov()["cameras"][0]
    assert (c["state"], c["state_text"]) == ("waiting", "Waiting for its card, as you logged Sep 10")
    assert [(g["why"], g["hours"]) for g in c["gaps"]] == [("card", 24)] and c["hours"] == 76
    assert c["reliability"]["unknown_hours"] == 24 and c["reliability"]["off_hours"] == 0
    f.photo("card", 95, got=h(99))
    c = f.cov()["cameras"][0]
    assert c["state"] == "running" and c["gaps"] == [] and c["hours"] == 96


def test_photos_that_come_later_count_inside_a_signal_outage(farm):
    f = farm(60)
    f.cam("cell")
    for x in range(0, 20):
        f.photo("cell", x)
    f.log("signal", 20, "cell")
    c = f.cov()["cameras"][0]
    assert c["state"] == "signal" and c["state_text"].startswith("No signal since Sep 7") and [g["why"] for g in c["gaps"]] == ["signal"]
    assert f.act()["sample"]["watched_hours"] == 20
    f.photo("cell", 30, "doe", got=h(50)), f.photo("cell", 50, got=h(50))
    c, a = f.cov()["cameras"][0], f.act()
    assert c["state"] == "running" and [(g["why"], g["start"], g["hours"]) for g in c["gaps"]] == [("signal", h(20).isoformat(), 10)]
    assert a["sample"]["watched_hours"] == c["hours"] == 41 and a["sample"]["hit_hours"] == 1
    assert c["hours"] == len(M.gather(f.con, f.s, {"cell"})[0].act)


def test_one_photo_in_the_minute_it_was_logged_as_off(farm):
    f = farm(12)
    f.cam("one")
    f.photo("one", h(8)), f.log("off", 8, "one"), f.log("on", 10, "one")
    c = f.cov()["cameras"][0]
    assert c["state"] == "running" and c["hours"] == 1 and c["covered_pct"] == 100
    assert f.act()["sample"]["watched_hours"] == 1


def test_reliability(farm):
    f = farm(24 * 40)
    f.cam("a"), f.cam("none")
    for x in [*range(0, 240, 2), *range(480, 720, 2)]:
        f.photo("a", x)
    f.log("off", 720, "a")
    a, none = f.cov()["cameras"]
    r = a["reliability"]
    assert r == {"outages": 2, "off_hours": 960 - 719, "unknown_hours": 480 - 239, "longest_gap_hours": 241, "photos_per_day": round(24 * 240 / 478, 1),
                 "last_30d_pct": round(100 * 239 / 720), "delay_hours": 0.0, "delay_p90_hours": 0.0}
    assert none["reliability"] == {"outages": 0, "off_hours": 0, "unknown_hours": 0, "longest_gap_hours": None, "photos_per_day": None,
                                   "last_30d_pct": None, "delay_hours": None, "delay_p90_hours": None}
    assert none["delivery"] == "unknown" and none["last_import"] is None and none["imports"] == []


def test_how_long_photos_take_without_the_first_import(farm):
    f = farm(24 * 20)
    for c in ("live", "late", "slow", "card", "phone", "old"):
        f.cam(c)
        for x in range(10):
            f.photo(c, x, got=h(200))                                  # everything it had taken, brought in at once
    for x in range(210, 230):
        f.photo("live", x, got=h(x + 1) + timedelta(minutes=5), read=h(24 * 19))      # read again later: it didn't come late
        f.photo("late", x, got=h(x + 20)), f.photo("slow", x, got=h(x + 100)), f.photo("card", x, got=h(x + 20))
        f.photo("phone", x, got=h(x if x % 5 else x + 6) + timedelta(minutes=9))
    f.imported("i", "sd", "card", 30, h(250).isoformat()), f.imported("j", "upload", "phone", 30, h(250).isoformat())
    at = {c["camera"]: (c["delivery"], c["reliability"]["delay_hours"], c["reliability"]["delay_p90_hours"]) for c in f.cov()["cameras"]}
    assert at["live"] == ("live", 1.0, 1.0) and at["old"] == ("unknown", None, None)
    assert at["late"][0] == "late" and at["slow"][0] == "batches" and at["card"][0] == "batches" and at["late"][1] == at["card"][1] == 19.9
    assert at["phone"][0] == "late" and at["phone"][1] == 0.1            # passed on by a phone, most of them at once


def test_a_delay_over_a_clock_change_is_in_real_hours():
    zone, first = ZoneInfo("America/Denver"), datetime(2026, 10, 25)
    ts = [datetime(2026, 11, 1, 0, 30)] * 5                              # the clocks go back at 2: 3:30 is 4 hours later
    assert coverage._delays([first, *ts], [first, *[datetime(2026, 11, 1, 3, 30)] * 5], datetime(2026, 11, 2), zone) == (4.0, 4.0)


def test_the_import_history(farm):
    f = farm(24 * 10)
    f.cam("c"), f.cam("s")
    for x in range(3):
        f.photo("c", x, got=h(50) + timedelta(minutes=x)), f.photo("c", 60 + x, got=h(80) + timedelta(minutes=1))
        f.photo("s", x, got=h(20) + timedelta(minutes=1)), f.photo("s", 100 + x, got=h(110 + x))
    utc = lambda n: h(n).replace(tzinfo=ZoneInfo("America/Denver")).astimezone(ZoneInfo("UTC")).isoformat()
    f.imported("i", "sd", "c", 3, utc(80)), f.imported("j", "sd", "c", 0, utc(90), skipped=55), f.imported("k", "upload", "c", 9, utc(95), state="failed")
    f.imported("m", "sftp", None, 7, utc(20))
    c, s = f.cov()["cameras"]
    assert c["last_import"] == {"at": h(90).isoformat(), "photos": 0, "skipped": 55, "source": "sd", "text": "Nothing new: all 55 photos were already here"}
    assert [(x["at"], x["source"], x["photos"], x["text"]) for x in c["imports"][1:]] == [
        (h(80).isoformat(), "sd", 3, "3 photos from a card"), ((h(50) + timedelta(minutes=2)).isoformat(), "sync", 3, "3 photos from the photo folder")]
    assert (c["imports"][1]["first"], c["imports"][1]["last"]) == ("2026-09-09T12:05:00", "2026-09-09T14:05:00") and c["imports"][0]["first"] is None
    assert [(x["source"], x["photos"]) for x in s["imports"]] == [("sync", 1)] * 3 + [("sftp", 3)] and s["imports"][-1]["text"] == "3 photos sent over SFTP"
    for x in range(20):
        f.photo("s", 120 + x, got=h(120 + x))
    assert len(f.cov()["cameras"][1]["imports"]) == 10


def test_spots(farm):
    f = farm(200)
    f.cam("a", group=1, name="Creek"), f.cam("b", group=1, name="Ridge"), f.cam("c", name="Oak")
    for x in range(0, 101):
        f.photo("a", x)
    for x in range(90, 121):
        f.photo("b", x)
    f.photo("c", 5)
    f.log("off", 121, "b"), f.log("off", 101, "a")
    two, oak = f.cov()["spots"]
    assert (two["key"], two["name"], two["cameras"], two["property_id"]) == ("view:a", "Creek and Ridge", ["a", "b"], 1)
    assert two["hours"] == 121 and two["bridged_hours"] == 20 and two["covered_pct"] == 60 and [g["why"] for g in two["gaps"]] == ["off"]
    assert two["state"] == "off" and two["state_text"].startswith("Creek: Off since") and two["last_photo"] == "2026-09-12T00:05:00"
    assert oak["key"] == "c" and oak["name"] == "Oak" and oak["hours"] == 1 and oak["gaps"][0]["why"] == "unknown"
    f.log("on", 150, "b"), f.photo("b", 190)
    assert f.cov()["spots"][0]["state"] == "running"


# ------------------------------------------------------------------ changes
def test_changes_oldest_first(farm):
    f = farm(24 * 60)
    f.cam("a", name="Creek")
    f.log("moved", 50, "a"), f.log("signal", 20, "a"), f.log("feeder", 30), f.log("moved", 24 * 400, "a"), f.log("check", 31, "a")
    with f.con as con:
        for at, on, since, times in (("", 1, "2026-09-01", '["06:30"]'), (h(40).isoformat(), 1, "2026-09-01", '["06:30", "17:00"]'),
                                     (h(60).isoformat(), 0, None, "[]"), (h(61).isoformat(), 0, None, '["07:00"]')):
            con.execute("INSERT INTO feeder_log (property_id, changed_at, enabled, since, times, seconds) VALUES (1, ?, ?, ?, ?, 8)", (at, on, since, times))
    got = f.cov()["changes"]
    assert [(x["kind"], x["camera"]) for x in got] == [("feeder_on", None), ("signal", "a"), ("feeder", None), ("feeder_times", None), ("moved", "a"), ("feeder_off", None)]
    assert got[0]["date"] == "2026-09-01T00:00:00" and got[3]["text"] == "The feeder’s times were changed to 6:30 AM, 5:00 PM"
    assert got[4] == {"date": h(50).isoformat(), "kind": "moved", "camera": "a", "name": "Creek", "property_id": 1, "text": "Creek was moved or aimed differently"}
    assert f.act()["changes"] == got and events.changes(f.con, set(), set(), "2027-01-01T00:00:00") == []


def test_a_feeder_set_before_its_changes_were_kept(farm):
    f = farm(500)
    f.cam("a")
    with f.con as con:
        con.execute("INSERT OR REPLACE INTO feeders (property_id, enabled, since, times, seconds) VALUES (1, 1, '2026-09-10', '[]', 5)")
    assert [(x["date"], x["kind"]) for x in f.cov()["changes"]] == [("2026-09-10T00:00:00", "feeder_on")]


# ------------------------------------------------------------------ the activity
def test_no_photos_at_all(farm):
    f = farm(0)
    a = f.act()
    assert a["from"] == a["to"] == "2026-09-07" and len(a["clock"]) == 24 and len(a["days"]) == len(a["weeks"]) == len(a["heatmap"]) == 1
    assert all(x["pct"] is None and x["watched"] == 0 for x in a["clock"]) and a["sample"]["confidence"] == "limited"
    assert a["cameras"] == a["spots"] == a["changes"] == [] and a["encounters"] == {"single": 0, "across": 0, "text": "No visits yet."}
    c = f.cov()
    assert c["spots"] == c["changes"] == c["cameras"] == []


def test_one_camera_by_hour_day_and_week(farm):
    f = farm(24 * 28 - 1)
    f.cam("a")
    for x in range(24 * 28):
        f.photo("a", x, "doe" if x % 24 == 6 or x % 48 == 7 else None, light="Dawn" if x % 24 == 6 else "Night")
    a = f.act()
    assert [(x["hit"], x["watched"], x["pct"]) for x in a["clock"]][5:9] == [(0, 28, 0), (28, 28, 100), (14, 28, 50), (0, 28, 0)]
    assert all(x["low"] <= x["pct"] <= x["high"] for x in a["clock"])
    assert len(a["heatmap"]) == 4 and a["heatmap"][0]["start"] == "2026-09-07" and a["heatmap"][0]["hits"][6] == 7 and a["heatmap"][0]["watched"] == [7] * 24
    assert len(a["days"]) == 28 and a["days"][0] == {"date": "2026-09-07", "visits": 2, "hit_hours": 2, "watched_hours": 24}
    assert sum(w["hit_hours"] for w in a["weeks"]) == a["sample"]["hit_hours"] == 42 and a["weeks"][0]["pct"] == 7
    cam = a["cameras"][0]
    assert cam["visits"] == a["sample"]["visits"] == 42 and cam["photos_per_visit"] == 1.0 and cam["night_pct"] == 33 and cam["photos"] == 42
    assert cam["last_seen"] == "2026-10-04T06:05:00" and a["spots"][0]["pct"] == cam["pct"] == 6
    assert [x["key"] for x in a["animals"]] == ["deer_all", "doe", "any"] and a["sample"]["confidence"] == "fair"
    assert a["encounters"]["text"] == "42 visits at one camera." and "one deer" in a["outcome"] and a["range_note"]
    assert f.act("doe")["name"] == "Doe" and f.act("buck")["sample"]["hit_hours"] == 0


def test_hours_nobody_watched_are_never_no_deer(farm):
    f = farm(24 * 21)
    f.cam("a")
    for x in [*range(0, 48), *range(24 * 14, 24 * 16)]:
        f.photo("a", x, "doe")
    a = f.act()
    assert a["sample"]["watched_hours"] == 96 and all(x["watched"] == x["hit"] == 4 and x["pct"] is None for x in a["clock"])      # under 14
    assert [(w["watched_hours"], w["pct"]) for w in a["weeks"]] == [(48, 100), (0, None), (48, 100), (0, None)]
    assert a["heatmap"][1]["watched"] == [0] * 24 and [d["watched_hours"] for d in a["days"]] == [24, 24, *[0] * 12, 24, 24, *[0] * 6]


def test_a_week_with_under_a_day_watched_has_no_percent(farm):
    f = farm(30)
    f.cam("a")
    for x in range(23):
        f.photo("a", x, "doe")
    assert f.act()["weeks"][0]["pct"] is None and f.act()["cameras"][0]["pct"] is None
    f.photo("a", 23)
    assert f.act()["weeks"][0]["pct"] == 96 and f.act()["cameras"][0]["low"] < 96


def test_an_outage_is_not_watched(farm):
    f = farm(60)
    f.cam("a")
    f.photo("a", 0), f.photo("a", 50), f.log("off", 10, "a"), f.log("on", 40, "a")
    assert f.act()["sample"]["watched_hours"] == 51 - 30


def test_cameras_on_one_spot_count_once_and_so_does_one_deer(farm):
    f = farm(24 * 4)
    f.cam("a", group=1, name="Creek"), f.cam("b", group=1, name="Ridge"), f.cam("c", name="Oak")
    for x in range(72):
        f.photo("a", x), f.photo("b", x)
    f.photo("a", h(10) + timedelta(minutes=20), "doe"), f.photo("b", h(10) + timedelta(minutes=21), "doe"), f.photo("a", 30, "doe"), f.photo("c", 50, "doe")
    a = f.act()
    assert a["sample"]["watched_hours"] == 72 and a["sample"]["hit_hours"] == 3 and a["sample"]["visits"] == 3
    assert a["encounters"] == {"single": 2, "across": 1, "text": "1 of 3 visits was seen by more than one camera and counts once."}
    two = next(x for x in a["spots"] if x["key"] == "view:a")
    assert (two["name"], two["watched_hours"], two["hit_hours"], two["visits"]) == ("Creek and Ridge", 72, 2, 2)
    assert {x["camera"]: x["visits"] for x in a["cameras"]} == {"a": 2, "b": 1, "c": 1}
    one = f.act(spot="view:a")
    assert [x["camera"] for x in one["cameras"]] == ["a", "b"] and one["sample"]["visits"] == 2 and f.act(camera="c")["sample"]["watched_hours"] == 1


def test_one_spot_on_two_properties_counts_its_deer_once(farm):
    f = farm(24)
    with f.con as con:
        con.execute("INSERT INTO properties (property_id, name, created_at) VALUES (2, 'North', 'x')")
    f.cam("a", group=1), f.cam("b", pid=2, group=1)
    f.photo("a", 5, "doe"), f.photo("a", 6), f.photo("b", h(5) + timedelta(minutes=6), "doe")
    a = f.act()
    assert a["sample"]["visits"] == a["encounters"]["across"] == 1 and len(a["spots"]) == 1
    assert f.act(prop=2)["sample"]["visits"] == 1 and [x["camera"] for x in f.act(prop=2)["cameras"]] == ["b"]


@pytest.mark.parametrize("day, hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 24)])
def test_the_days_the_clocks_change(farm, day, hours):
    t0 = datetime.combine(day - timedelta(days=1), datetime.min.time())
    f = farm(72, t0=t0)
    f.cam("a")
    for x in range(0, 72, 6):
        f.photo("a", x, "doe")
    a = f.act()
    assert [d["watched_hours"] for d in a["days"]][:2] == [24, hours]                   # 2 AM never was, in spring
    assert sum(x["watched"] for x in a["clock"]) == a["sample"]["watched_hours"]
    assert activity.skipped_hours(day, day, f.s.zone) == ({datetime(2026, 3, 8, 2)} if hours == 23 else set())


def test_junk_and_future_times_and_a_clock_never_set_are_left_out(farm):
    f = farm(48)
    f.cam("a")
    for x in range(40):
        f.photo("a", x)
    f.photo("a", datetime(2099, 1, 1), "doe"), f.photo("a", datetime(2000, 1, 1), "doe")
    with f.con as con:
        con.execute("UPDATE photos SET ts = '2026-02-30T00:00:00' WHERE photo_id = 3")
    a = f.act()
    assert a["from"] == "2026-09-07" and a["to"] == "2026-09-09" and a["sample"]["visits"] == 0 and a["sample"]["watched_hours"] == 40


def test_ranges_widen_when_weeks_differ_and_hold_for_thousands_of_hours():
    even, swings = [(20, 100)] * 10, [(0, 100), (40, 100)] * 5
    assert activity.deflate([activity.spread(even)]) == 1.0 and activity.deflate([activity.spread(swings)]) > 5
    a, b = activity.rate(200, 1000, 24, 1.0), activity.rate(200, 1000, 24, activity.deflate([activity.spread(swings)]))
    assert a["pct"] == b["pct"] == 20 and b["high"] - b["low"] > a["high"] - a["low"]
    assert activity.deflate([activity.spread([(20, 100)])]) == activity.THIN
    assert activity.rate(2000, 60000, 24, 1.0)["pct"] == 3 and activity.rate(0, 60000, 24, 1.0)["low"] == 0


# ------------------------------------------------------------------ through the API
@pytest.fixture
def api(service):
    with service.writer() as con:
        con.execute("INSERT INTO cameras (camera, name, property_id, created_at) VALUES ('c1', 'Creek', 1, 'x'), ('c2', 'Ridge', 1, 'x')")
    return TestClient(create_app(service)), service


def test_logging_the_new_kinds(api):
    c, svc = api
    post = lambda **b: c.post("/api/v1/refills", headers=H, json={"ts": "2026-09-02T08:00:00", **b})
    for kind in ("awaiting", "signal"):
        assert post(kind=kind).status_code == 422 and post(kind=kind, camera="c1").status_code == 201
    assert post(kind="feeder").status_code == 201 and post(kind="feeder", camera="c1").json()["camera"] == "c1"
    assert {"awaiting", "signal", "feeder"} <= {r["kind"] for r in c.get("/api/v1/refills", headers=H).json()}
    assert c.get("/api/v1/coverage", headers=H).json()["cameras"][0]["state"] == "waiting"


def test_picking_what_the_coverage_is_for(api):
    c, _ = api
    cams = lambda q: [x["camera"] for x in c.get("/api/v1/coverage" + q, headers=H).json()["cameras"]]
    assert cams("") == cams("?property=1") == cams("?properties=1") == ["c1", "c2"] and cams("?camera=c2") == cams("?cameras=c2") == ["c2"]
    assert cams("?camera=nope") == cams("?property=99") == cams("?property=99&camera=c1") == []
    assert c.get("/api/v1/coverage?cameras=nope", headers=H).status_code == c.get("/api/v1/coverage?properties=99", headers=H).status_code == 404


def test_activity_over_the_api_is_the_owners(api):
    c, _ = api
    key = c.post("/api/v1/share-keys", headers=H, json={"label": "Friend", "scopes": ["forecast"]}).json()["token"]
    assert c.get("/api/v1/activity").status_code == 401 and c.get("/api/v1/activity", headers={"Authorization": f"Bearer {key}"}).status_code == 403
    assert c.get("/api/v1/activity?property=1&camera=c1&spot=c1", headers=H).json()["animal"] == "deer_all"
    for q in ("animal=unicorn", "property=99", "camera=nope", "spot=nope"):
        assert c.get("/api/v1/activity?" + q, headers=H).status_code == 404
    assert c.get("/api/v1/activity?camera=c1&spot=c2", headers=H).json()["cameras"] == []


# ------------------------------------------------------------------ old databases, and taking a merge back
def test_old_rows_mean_what_they_did(farm):
    f = farm(30)
    f.cam("a")
    for x in range(20):
        f.photo("a", x)
    f.log("", 5), f.log("card", 6, "a"), f.log("signal", 7)                             # a kind about a camera without one
    with f.con as con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, 'junk', 'a', 'off'), (1, '2026-13-40', 'gone', 'moved')")
        con.execute("UPDATE photos SET processed_at = NULL, queued_at = 'junk' WHERE photo_id < 9")
    a, c = f.act(), f.cov()
    assert a["changes"] == c["changes"] == [] and c["cameras"][0]["hours"] == a["sample"]["watched_hours"] == 20


def test_an_undone_merge_leaves_nothing_under_the_propertys_number(farm):
    f = farm(0)
    with f.con as con:
        con.execute("INSERT INTO properties (property_id, name, created_at) VALUES (7, 'North', 'x')")
        con.execute("INSERT INTO feeder_log (property_id, changed_at, enabled, times) VALUES (7, 'x', 1, '[]')")
        con.execute("INSERT INTO issued (property_id, animal, date, made_at, model, hours) VALUES (7, 'doe', 'x', 'x', 'x', '[]')")
        merge._undo_step(con, "property", merge._row(con, "properties", "property_id", 7), f.s)
    for t in ("properties", "feeder_log", "issued"):
        assert f.con.execute(f"SELECT count(*) FROM {t} WHERE property_id = 7").fetchone()[0] == 0


def test_the_export_has_the_weather_as_it_was_given_without_the_place(farm, tmp_path):
    f = farm(0)
    with f.con as con:
        con.execute("INSERT INTO weather_issued (point, made_on, hours) VALUES ('40.0,-100.0', '2026-09-07', '[]')")
    assert auditfile.write(f.con, tmp_path / "out.db", f.s)["weather_issued"] == 1
    out = db.connect(tmp_path / "out.db")
    assert tuple(out.execute("SELECT * FROM weather_issued").fetchone()) == ("place_1", "2026-09-07", "[]")


# ------------------------------------------------------------------ what nobody was there for isn't a trip
def test_no_signal_and_a_card_still_out_are_not_people_at_the_spot(tmp_path):
    from chforecast import events
    con = db.init(tmp_path / "t.db")
    for i, kind in enumerate(("off", "signal", "awaiting", "card", "feeder", "")):
        con.execute("INSERT INTO refills (ts, note, property_id, kind) VALUES (?, '', 1, ?)", (f"2026-11-0{i + 1}T08:00", kind))
    assert [r[0][9] for r in con.execute(events.TRIPS_SQL)] == ["4", "5", "6"]


def test_the_range_of_a_big_count_is_a_number():
    from chforecast import odds
    assert odds.outside(2000, 8000) == (24, 26) and odds.outside(3, 10) == (15, 50)
