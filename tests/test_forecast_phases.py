"""Camera events and coverage, the chance for a day, the forecasts kept to be checked later, the self-check's fair score, and the
export with nothing private in it. Made-up data; nothing leaves the tests."""
import json
import sqlite3
from datetime import date, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import auditfile, clock, coverage, daily, db, events, fcmodel as M, forecast, issued, odds, selfcheck
from chforecast.api import create_app
from chforecast.config import Settings
from tests.test_forecast_accuracy import demo  # noqa: F401
from tests.test_forecast_phase1 import _demo, _two_cams

H = {"Authorization": "Bearer test-token"}
T0 = datetime(2026, 11, 2)


def h(n):
    return T0 + timedelta(hours=n)


# ------------------------------------------------------------------ what was logged about a camera
def test_outages_end_with_the_next_start_or_photo():
    assert events.outages([(h(5), "off"), (h(20), "on")], []) == [(h(5), h(20))]
    assert events.outages([(h(5), "off")], [h(1), h(9)]) == [(h(5), h(9))]             # a photo: it was running
    assert events.outages([(h(5), "off"), (h(20), "on")], [h(9)]) == [(h(5), h(9))]
    assert events.outages([(h(5), "off"), (h(6), "removed")], []) == [(h(5), None)]
    assert events.outages([(h(5), "on"), (h(6), "moved")], []) == []
    # logged from the last photo's minute, or a day early: silent since, so it's off since that photo, not running again
    last, day3 = h(5) + timedelta(seconds=45), timedelta(hours=72)
    assert events.outages([(h(5), "off")], [h(1), last]) == [(h(5), None)]
    assert events.outages([(h(0), "off")], [h(1), last], h(200), day3) == [(last, None)]
    assert events.outages([(h(0), "off")], [h(1), last], h(20), day3) == [(h(0), h(1))]             # not silent for long: it runs
    assert events.outages([(h(0), "off")], [h(1), h(100)], h(300), day3) == [(h(0), h(1))]          # days of photos after: it ran
    hours = [h(n) for n in range(10)]
    assert events.without(hours, [(h(3) + timedelta(minutes=30), h(6))]) == [h(n) for n in (0, 1, 2, 3, 6, 7, 8, 9)]


def _cams(tmp_path, now, monkeypatch, **photos):
    """photos: camera -> hours (from T0) with a photo of a doe."""
    con = db.init(tmp_path / "x.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False, api_token="test-token")
    monkeypatch.setattr(clock, "now", lambda z=None: now.replace(tzinfo=z))
    n = 0
    with con:
        for c, hs in photos.items():
            con.execute("INSERT INTO cameras (camera, name, property_id, created_at) VALUES (?, ?, 1, '2026-09-01T00:00:00')", (c, c.title()))
            for x in hs:
                n, t = n + 1, (h(x) + timedelta(minutes=5)).isoformat()
                con.execute("INSERT INTO photos (photo_id, path, size, status, camera, cam_time, ts, ir, persons, queued_at, processed_at) "
                            "VALUES (?, ?, 1, 'done', ?, ?, ?, 0, 0, ?, ?)", (n, f"{c}/{n}.jpg", c, t, t, t, t))
                con.execute("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, light, moon) "
                            "VALUES (?, ?, ?, 'doe', 1, .9, .9, 'model', 'Day', 'New')", (n, t, c))
    return con, s


def _log(con, cam, x, kind):
    with con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, ?, ?)", (h(x).isoformat(), cam, kind))


def test_a_logged_outage_is_unknown_and_another_camera_covers_it(tmp_path, monkeypatch):
    con, s = _cams(tmp_path, h(200), monkeypatch, card=[0, 48, 96, 150, 198], cell=range(60, 80))
    before = M.gather(con, s, {"card", "cell"})[0]
    assert h(70) in before.keyhours["card"] and len(before.act) == 199
    _log(con, "card", 50, "off")
    p = M.gather(con, s, {"card", "cell"})[0]
    assert h(70) not in p.keyhours["card"] and h(70) in p.act               # the other one was there
    assert h(55) not in p.act and h(90) not in p.act                        # nobody was: unknown, not "no deer"
    assert h(96) in p.act and h(120) in p.act                               # its next photo ended it
    assert not p.people                                                     # and nobody was at the spot for that
    cov = coverage.build(con, s)
    card, cell = cov["cameras"]
    assert card["state"] == "running" and [g["why"] for g in card["gaps"]] == ["off"] and card["hours"] == 199 - 46
    assert cell["state"] == "quiet" and cell["gaps"][-1]["why"] == "unknown"
    site = cov["properties"][0]
    assert site["hours"] == len(p.act) and site["bridged_hours"] == 20 and site["cameras"] == ["card", "cell"]
    assert sum(x["hours"] for x in site["segments"]) == site["hours"]


def test_what_state_a_camera_is_in(tmp_path, monkeypatch):
    con, s = _cams(tmp_path, h(500), monkeypatch, a=[0, 24, 48], b=[480, 499], c=[0, 20], d=[0, 24], e=[])
    with con:
        con.execute("INSERT INTO imports (import_id, source, state, camera, started_at) VALUES ('i', 'sd', 'done', 'd', 'x')")
    _log(con, "a", 50, "removed"), _log(con, "c", 22, "off")
    at = {c["camera"]: c for c in coverage.build(con, s)["cameras"]}
    assert {k: v["state"] for k, v in at.items()} == {"a": "removed", "b": "running", "c": "off", "d": "waiting", "e": "none"}
    assert at["a"]["covered_pct"] == 98 and "Taken down Nov 4" == at["a"]["state_text"]      # only until it was taken down
    assert at["a"]["gaps"][-1]["why"] == "off" and at["a"]["gaps"][-1]["end"] == h(500).isoformat()
    assert at["e"]["segments"] == [] and at["e"]["covered_pct"] is None
    assert coverage.build(con, s, set())["cameras"] == []


def test_a_camera_logged_as_stopped_isnt_waited_for_unless_its_card_has_more(tmp_path):
    con, s = _two_cams(tmp_path, True)
    last = datetime(2026, 10, 10, 23, 5)
    assert M.gather(con, s, {"busy", "cell"})[0].until == last.replace(minute=0)
    for when, waits in ((last + timedelta(hours=5), False), (last + timedelta(days=8), True)):
        con.execute("DELETE FROM refills")
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'busy', 'off')", (when.isoformat(),))
        p = M.gather(con, s, {"busy", "cell"})[0]
        assert (p.until is not None) is waits and bool(p.gone) is not waits


# ------------------------------------------------------------------ through the API
@pytest.fixture
def api(service):
    with service.writer() as con:
        con.execute("INSERT INTO cameras (camera, name, property_id, created_at) VALUES ('c1', 'Creek', 1, 'x')")
    return TestClient(create_app(service)), service


def test_camera_events_over_the_api(api):
    c, svc = api
    for kind in events.KINDS:
        assert c.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T08:00:00", "kind": kind}).status_code == 422
        r = c.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T08:00:00", "kind": kind, "camera": "c1"})
        assert r.status_code == 201 and r.json()["kind"] == kind
    assert c.post("/api/v1/refills", headers=H, json={"ts": "2026-11-02T08:00:00", "kind": "exploded", "camera": "c1"}).status_code == 422
    cov = c.get("/api/v1/coverage", headers=H).json()
    assert sorted(e["kind"] for e in cov["cameras"][0]["events"]) == sorted(events.KINDS)
    assert c.get("/api/v1/coverage?property=99", headers=H).json()["cameras"] == []


def test_the_feeders_changes_are_kept(api):
    c, svc = api
    on = {"enabled": True, "since": "2026-10-01", "times": ["06:30"], "seconds": 8}
    put = lambda b: c.put("/api/v1/feeder?property=1", headers=H, json=b)
    assert put(on).status_code == 200 and put(on).status_code == 200                 # the same again: nothing new
    assert put({**on, "times": ["06:30", "17:00"]}).status_code == 200 and put({**on, "enabled": False}).status_code == 200
    with svc.writer() as con:
        got = [tuple(r) for r in con.execute("SELECT enabled, times FROM feeder_log ORDER BY log_id")]
    assert got == [(1, '["06:30"]'), (1, '["06:30", "17:00"]'), (0, '["06:30"]')]


def test_a_feeder_from_before_is_dated_by_its_own_start(api):
    c, svc = api
    with svc.writer() as con:
        con.execute("UPDATE feeders SET enabled = 1, since = '2026-09-01', times = '[\"07:00\"]'")
    assert c.put("/api/v1/feeder?property=1", headers=H, json={"enabled": False, "since": None, "times": [], "seconds": 8}).status_code == 200
    with svc.writer() as con:
        got = [tuple(r) for r in con.execute("SELECT enabled, changed_at FROM feeder_log ORDER BY log_id")]
    assert got[0] == (1, "2026-09-01T00:00:00") and got[1][0] == 0 and got[1][1] > got[0][1]


def test_only_the_owner_gets_them(api):
    c, _ = api
    key = c.post("/api/v1/share-keys", headers=H, json={"label": "Friend", "scopes": ["forecast"]}).json()["token"]
    for path in ("/api/v1/coverage", "/api/v1/forecast/check", "/api/v1/admin/audit-export"):
        assert c.get(path).status_code == 401
        assert c.get(path, headers={"Authorization": f"Bearer {key}"}).status_code == 403
        assert c.get(path, headers=H).status_code == 200


# ------------------------------------------------------------------ a recent change is said, without naming a camera
def test_a_recent_move_or_feeder_is_said_for_two_weeks(tmp_path, monkeypatch):
    con, s = _cams(tmp_path, h(24 * 10), monkeypatch, creek=range(0, 240, 6))
    say = lambda now: M.last_change(M.gather(con, s, {"creek"}), now)
    assert say(h(240)) is None
    _log(con, "creek", 100, "moved")
    got = say(h(240))
    assert got == (h(100), "moved") and "reek" not in M.CHANGE_WORDS[got[1]]
    assert say(h(100 + 24 * 15)) is None and say(h(50)) is None                       # two weeks later; before it
    con.execute("UPDATE feeders SET enabled = 1, since = '2026-11-08'")
    assert say(h(240))[1] == "feeder_on"
    con.execute("UPDATE feeders SET since = 'junk'")
    assert say(h(240))[1] == "moved"


# ------------------------------------------------------------------ the chance for a day
def _history(hit, n=60, hour=7):
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(n)]
    return odds.History({"a": {datetime(d.year, d.month, d.day, x) for d in days for x in range(24)}},
                        [datetime(d.year, d.month, d.day, hour) for i, d in enumerate(days) if hit(i)], lambda d: (360.0, 1080.0)), days


def test_the_chance_for_a_day_follows_recent_days_and_stays_a_chance():
    hist, days = _history(lambda i: i < 30)                                            # came daily, then stopped
    x = daily.one(hist, "daylight", days[-1] + timedelta(days=1), "deer_all", "Any deer")
    assert x["check"]["method"] == "recent" and x["check"]["brier"] < x["check"]["season_brier"]
    assert x["pct"] < 30 and x["low"] <= x["pct"] <= x["high"] and (x["hits"], x["days"]) == (0, 21)
    for hit in (lambda i: True, lambda i: False):
        x = daily.one(_history(hit)[0], "all_day", days[-1], "deer_all", "Any deer")
        assert 1 <= x["low"] <= x["pct"] <= x["high"] <= 99
    night, _ = _history(lambda i: True, hour=2)
    both = daily.build(night, type("P", (), {"property_id": 1, "name": "Home"}), days[-1], "deer_all", "Any deer")
    assert both["daylight"]["pct"] < 10 and both["all_day"]["pct"] > 90 and both["daylight"]["property"] == "Home"


def test_the_plain_season_share_is_used_where_it_did_better():
    rng = np.random.default_rng(2)
    even = rng.random(120) < 0.5
    hist, days = _history(lambda i: even[i], 120)                                     # no pattern: chasing it only hurts
    x = daily.one(hist, "daylight", days[-1], "deer_all", "Any deer")
    assert x["check"]["season_brier"] < x["check"]["brier"] and x["check"]["method"] == "season"
    assert x["pct"] == round(100 * (even.sum() + .5) / 121)


def test_no_day_chance_from_too_little_or_too_old():
    hist, days = _history(lambda i: True, 13)
    assert daily.one(hist, "daylight", days[-1], "deer_all", "Any deer") is None
    hist, days = _history(lambda i: True)
    assert daily.one(hist, "daylight", days[-1] + timedelta(days=40), "deer_all", "Any deer") is None
    hist.hours[days[0]]["a"].discard(9)                                                # a day not watched all through
    assert len(daily.days_of(hist, "daylight")) == 59
    assert daily.combine([{"daylight": None, "all_day": None}]) == {"daylight": None, "all_day": None}


def test_no_day_is_predicted_with_itself_or_later_ones():
    hist, _ = _history(lambda i: i % 3 == 0)
    full = daily.days_of(hist, "daylight")
    a, b = daily.check(full[:40]), daily.check(full[:40] + [(d, not v) for d, v in full[40:]])
    k = a["tested_days"]
    again = daily.check(full[:40])
    assert a == again and k == 40 - daily.WARM and b["tested_days"] == len(full) - daily.WARM


# ------------------------------------------------------------------ the forecasts as they were given
def test_the_forecast_is_kept_the_day_before_and_scored_after(demo, tmp_path, monkeypatch):  # noqa: F811
    con, s = _demo(demo, tmp_path)
    kept = {}
    f = forecast.build(con, s, kept=kept)
    assert {r["animal"] for r in kept["rows"]} == set(f["animals"]) and kept["score"] == {}
    today = clock.now(s.zone).date()
    with con:
        issued.keep(con, kept["rows"], today, "first")
        issued.keep(con, kept["rows"], today, "last")
    rows = con.execute("SELECT date, made_at, hours FROM issued").fetchall()
    assert {(r["date"], r["made_at"]) for r in rows} == {((today + timedelta(days=1)).isoformat(), "last")}    # the last one of the day
    assert all(len(json.loads(r["hours"])) == 24 for r in rows)
    # a day the cameras watched: scored on its shooting-light hours
    p = M.gather(con, s, {r[0] for r in con.execute("SELECT camera FROM cameras")})[0]
    days = sorted({x.date() for x in p.act})[-10:-1]
    with con:
        con.execute("DELETE FROM issued")
        for d in days:
            con.execute("INSERT INTO issued VALUES (?, 'deer_all', ?, 'x', 'm', 60, ?)", (p.pl.property_id, d.isoformat(), json.dumps([[x, .25] for x in range(24)])))
        con.execute("INSERT INTO issued VALUES (?, 'deer_all', '2020-01-01', 'x', 'm', 60, 'junk')", (p.pl.property_id,))
    kept = {}
    forecast.build(con, s, kept=kept)
    x = kept["score"]["deer_all"]
    lit = {t for t, sh in zip(p.act, p.shoot) if sh}
    assert x["hours"] == sum(t.date() in days for t in lit) and x["days"] == len(days) and x["said"] == .25 and x["enough"]
    assert x["day"]["said"] == .6 and 0 <= x["seen"] <= 1 and sum(b["n"] for b in x["calibration"]) == x["hours"]


def test_the_report(demo, tmp_path):  # noqa: F811
    con, s = _demo(demo, tmp_path)
    selfcheck.save(con, selfcheck.run(con, s))
    forecast.rebuild(con, s)
    r = forecast.check_report(con)
    a = r["animals"]["deer_all"]
    assert a["scores"]["brier"] and set(a["baselines"]) == {"season", "recent", "clock"} and a["honest"]["low"] <= a["honest"]["bss"] <= a["honest"]["high"]
    assert a["day"]["daylight"]["tested_days"] and json.dumps(r)
    empty = db.init(tmp_path / "empty.db")
    assert forecast.check_report(empty)["animals"] == {}


# ------------------------------------------------------------------ the self-check's fair score
def test_a_lucky_version_doesnt_flatter_itself():
    """Many versions of pure noise: the best one looks better than the usual rate; picked week by week, it doesn't."""
    rng = np.random.default_rng(4)
    y = (rng.random(8 * 60) < 0.3).astype(float)
    def ev():
        return {"fl": [{"te": np.arange(k * 60, k * 60 + 60), "pc": np.clip(.3 + rng.normal(0, .12, 60), .01, .99), "base": .3} for k in range(8)]}
    evs = [ev() for _ in range(40)]
    alone = [1 - sum(np.sum((f["pc"] - y[f["te"]]) ** 2) for f in e["fl"]) / np.sum((.3 - y) ** 2) for e in evs]
    fair = selfcheck.honest(evs, y)
    assert fair["bss"] < max(alone) and fair["low"] <= fair["bss"] <= fair["high"] and fair["weeks"] == 8
    good = {"fl": [{"te": np.arange(k * 60, k * 60 + 60), "pc": np.where(y[k * 60:k * 60 + 60] > 0, .8, .1), "base": .3} for k in range(8)]}
    assert selfcheck.honest([evs[0], good], y)["bss"] > .5                              # a truly better one is found


# ------------------------------------------------------------------ bucks and does the sorter can't tell apart
@pytest.mark.parametrize("right,tested,hides", [(6, 10, True), (7, 10, False), (9, 9, True)])
def test_no_percentage_for_bucks_when_the_sorter_mixes_them_up(demo, tmp_path, right, tested, hides):  # noqa: F811
    con, s = _demo(demo, tmp_path)
    m = selfcheck.load(con)
    m["setup"] = selfcheck.setup_mark(con, s)
    for g in ("deer_all", "buck", "doe"):
        if g in m["groups"]:
            m["groups"][g].update(show_pct=True, cal={"a": 0.0, "b": 1.0})
    selfcheck.save(con, m)
    (tmp_path / "trained_classifier.json").write_text(json.dumps({"estimate": {"trained": {"by_sex": {"buck": {"tested": 30, "right": 30}, "doe": {"tested": tested, "right": right}}}}}))
    a = forecast.build(con, s)["animals"]
    assert a["deer_all"]["show_pct"] and a["doe"]["show_pct"] is not hides
    if hides:
        assert a["doe"]["pct_reason"] == "not_reliable" and (f"{right} of {tested}" if tested >= 10 else "10 bucks") in a["doe"]["pct_note"]
        assert a["doe"]["day_chance"] == {"daylight": None, "all_day": None} and a["doe"]["day_note"] == a["doe"]["pct_note"] and a["deer_all"]["day_chance"]["all_day"]
        guest = forecast.for_guest(forecast.build(con, s))["animals"]["doe"]
        assert "Teach" not in guest["pct_note"] + guest["day_note"]
    else:
        assert a["doe"]["day_note"] is None and a["doe"]["day_chance"]["all_day"]
    (tmp_path / "trained_classifier.json").write_text("{")
    assert forecast.mixes_up_bucks(s) == forecast.UNTESTED_NOTE


# ------------------------------------------------------------------ the export
def test_the_export_has_the_history_and_nothing_private(tmp_path, monkeypatch):
    con, s = _cams(tmp_path, h(200), monkeypatch, **{"back forty": range(0, 50, 5)})
    with con:
        con.execute("UPDATE cameras SET lat = 41.1234, lon = -87.4321, note = 'SECRETNOTE'")
        con.execute("UPDATE properties SET name = 'SECRETNAME', note = 'SECRETNOTE', lat = 41.1234, lon = -87.4321")
        con.execute("INSERT INTO refills (property_id, ts, camera, kind, note) VALUES (1, '2026-11-02T08:00:00', 'back forty', 'off', 'SECRETNOTE')")
        con.execute("INSERT INTO weather_hourly (point, ts, temp_f, final) VALUES ('41.1,-87.4', '2026-11-02T08:00', 40, 1)")
        db.set_meta(con, "some_token", "SECRETTOKEN")
    dest = tmp_path / "out.db"
    rows = auditfile.write(con, dest, s)
    assert rows["photos"] == 10 and rows["sightings"] == 10 and rows["refills"] == 1
    raw = dest.read_bytes().lower()
    for bad in (b"secret", b"back forty", b".jpg", b"41.1", b"87.4", b"token"):
        assert bad not in raw, bad
    out = sqlite3.connect(dest)
    assert out.execute("SELECT DISTINCT camera FROM photos").fetchall() == [("camera_1",)]
    assert out.execute("SELECT camera, kind FROM refills").fetchall() == [("camera_1", "off")]
    assert ("tz", "America/Denver") in out.execute("SELECT * FROM settings").fetchall()
    with pytest.raises(FileExistsError):
        auditfile.write(con, dest, s)


def test_the_export_over_the_api_leaves_nothing_behind(api):
    c, svc = api
    r = c.get("/api/v1/admin/audit-export", headers=H)
    assert r.status_code == 200 and r.content.startswith(b"SQLite format 3") and "history" in r.headers["content-disposition"]
    assert not list(svc.settings.data_dir.glob("audit-*"))
