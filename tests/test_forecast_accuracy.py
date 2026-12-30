"""The forecast's accuracy work (docs/forecast-math.md): the model's pieces (fcmodel.py), its self-check
(selfcheck.py), and what the API sends when a percentage isn't reliable yet (p: null)."""
import json
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from chforecast import clock, db, fcmodel as M, forecast, selfcheck
from chforecast.config import Settings
from tests.conftest import DEMO_NOW

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ the model's pieces
def test_since_people_ignores_a_visit_later_in_the_same_hour():
    h = datetime(2026, 11, 1, 7)
    # a person at 7:40 came after anything seen at 7:10: it doesn't count for the 7 o'clock hour (the leak)
    assert M.since_people(h, [datetime(2026, 11, 1, 7, 40)]) is None
    assert M.since_people(h, [datetime(2026, 11, 1, 7, 0)]) is None          # one at the very start neither
    assert M.since_people(h, [datetime(2026, 11, 1, 5, 0), datetime(2026, 11, 1, 7, 40)]) == 2.0
    assert M.since_people(h + timedelta(hours=1), [datetime(2026, 11, 1, 7, 40)]) == pytest.approx(20 / 60)


def _prop(people=(), auto=None):
    return M.Prop(pl=None, cams=[], act=[], ncam={}, rec={}, fc={}, people=list(people), sightings=[],
                  auto=auto, cams_now=1)


def test_future_since_counts_the_sit_itself():
    known = datetime(2026, 11, 1, 12)
    p = _prop([datetime(2026, 10, 25, 9)])
    # in shooting light the hunter is there: "under 12 h" whatever the log says
    assert M.future_since(p, datetime(2026, 11, 3, 7), True, known) == M.SIT == "under 12 h"
    # other hours: counted on from the last visit known (8 days before)
    assert M.future_since(p, datetime(2026, 11, 2, 22), False, known) == M.since_bucket((8 * 24 + 13))
    # no visit known: unknown
    assert M.future_since(_prop(), datetime(2026, 11, 2, 22), False, known) is None
    # an automatic feeder: the average of the fed buckets
    fed = M.future_since(_prop(auto=datetime(2026, 10, 1)), datetime(2026, 11, 2, 22), False, known)
    assert fed == M.FED and abs(sum(fed.values()) - 1) < 1e-9


def test_encode_takes_shares_of_a_category():
    cols = [("since", "under 12 h"), ("since", "12-48 h"), ("since", "2-7 d")]
    X = M.encode([{"since": {"under 12 h": 0.5, "12-48 h": 0.5}}, {"since": "2-7 d"}, {"since": None}], cols)
    assert X.tolist() == [[0.5, 0.5, 0], [0, 0, 1], [0, 0, 0]]


def test_pairs_follow_each_property_when_rows_interleave():
    h0 = datetime(2026, 11, 1, 6)
    hours = [h0, h0, h0 + timedelta(hours=1), h0 + timedelta(hours=1)]
    a, b = M.pairs(hours, [True] * 4, [1, 2, 1, 2])
    assert sorted(zip(a.tolist(), b.tolist())) == [(0, 2), (1, 3)]


def test_sit_k_and_sit_p():
    # visits come in runs: when hour 1 had none, hour 2 has fewer than its usual share
    y = np.array([1, 1, 0, 0] * 25 + [0, 1] * 25, float)
    a = np.arange(0, len(y), 2)
    k, n = M.sit_k(y, a, a + 1)
    assert n == len(a) and M.SIT_K[0] <= k < 1
    assert M.sit_p(0.2, 0.2, 1.0) == pytest.approx(0.36)
    assert M.sit_p(0.2, 0.2, 0.5) == pytest.approx(1 - 0.8 * 0.9)


def test_platt_fixes_an_overconfident_model():
    rng = np.random.default_rng(1)
    true = rng.uniform(0.05, 0.4, 4000)
    y = (rng.uniform(size=true.size) < true).astype(float)
    raw = M.sigmoid(2.5 * M.logit(true))                       # too spread out
    cal = M.platt(raw, y)
    assert 0.25 < cal["b"] < 0.6
    fixed = M.calibrate(raw, cal)
    assert abs(fixed.mean() - y.mean()) < 0.01
    assert np.mean((fixed - y) ** 2) < np.mean((raw - y) ** 2)
    assert M.calibrate(raw, None).tolist() == raw.tolist()


def test_season_dates():
    assert M.month_day("11-05") == (11, 5) and M.month_day("2026-11-05") == (11, 5) and M.month_day("2-29") == (2, 29)
    assert M.month_day("13-01") is None and M.month_day("11/05") is None and M.month_day("") is None
    assert M.md_text("2026-1-5") == "01-05" and M.md_text("nope") == ""
    assert M.rut_bucket(date(2026, 11, 12), (11, 10)) == "peak rut"
    assert M.rut_bucket(date(2026, 10, 25), (11, 10)) == "pre-rut"
    assert M.rut_bucket(date(2026, 1, 5), (11, 10)) == "not rut"
    assert M.rut_bucket(date(2026, 11, 12), None) is None
    assert M.opener_bucket(date(2026, 11, 1), (11, 15)) == "before the opener"
    assert M.days_from(date(2027, 1, 2), (12, 30)) == 3         # across the new year


def test_bands_match_the_web():
    # the web's qOfRatio: < 0.6 | < 0.87 | < 1.15 | < 2 | more; the old words follow the same cut points (FM13)
    assert [M.q_of_ratio(r) for r in (0.5, 0.6, 0.86, 0.87, 1.14, 1.15, 1.99, 2.0)] == [1, 2, 2, 3, 3, 4, 4, 5]
    assert [M.heat(r) for r in (0.5, 0.8, 1.0, 1.5, 3)] == ["cold", "cold", "usual", "warm", "hot"]


def test_the_moon_in_the_model():
    """Neither where it is nor its phase is in the model by itself: each only where the self-check finds it helps."""
    assert "moonpos" not in M.DEFAULT["feats"] and {"moonpos", "moon"} <= set(M.FACTORS)
    assert "moon" not in M.DEFAULT["feats"] and M.with_phase(M.with_phase(M.DEFAULT))["feats"] == M.DEFAULT["feats"] + ["moon"]
    assert "cams" not in M.DEFAULT["feats"] and "tanom" not in M.DEFAULT["feats"]


# ------------------------------------------------------------------ windows and hours, with and without a %
def test_windows_link_the_two_hours_and_hide_the_percentage_when_asked():
    hours = [datetime(2026, 11, 1, h) for h in range(6, 10)]
    p = np.array([0.3, 0.3, 0.1, 0.1])
    w = forecast.windows(hours, p, [True] * 4, k=0.5, usual_sit=0.2)
    assert w[0]["p"] == pytest.approx(1 - 0.7 * 0.85, abs=1e-4) and w[0]["pct"] == 40
    assert w[0]["ratio"] == pytest.approx(w[0]["p"] / 0.2, abs=1e-3)
    off = forecast.windows(hours, p, [True] * 4, k=0.5, usual_sit=0.2, show_pct=False, power=0.8)
    assert [x["start"] for x in off] == [x["start"] for x in w]       # the same sits, in the same order
    assert off[0]["p"] is None and off[0]["pct"] is None and off[0]["ratio"] == pytest.approx((w[0]["p"] / 0.2) ** 0.8, abs=1e-3)
    assert "_p" in off[0]                                             # the ranking value, dropped before it's sent
    h = forecast.hour_out(hours[0], 0.3, 0.1, show_pct=False)
    assert h["p"] is None and h["ratio"] == 3.0 and h["q"] == 5 and h["heat"] == "hot"
    assert forecast.hour_out(hours[0], 0.3, 0.1)["p"] == 0.3


def test_ratio_power_shrinks_an_overrated_top():
    rng = np.random.default_rng(3)
    pw = rng.uniform(0.05, 0.6, 3000)
    seen = 0.2 + 0.4 * (pw - 0.2)                                     # the top did better, but not as much as said
    yw = (rng.uniform(size=pw.size) < np.clip(seen, 0.01, 0.99)).astype(float)
    beta = selfcheck.ratio_power(pw, yw, np.full(pw.size, 0.2))
    assert selfcheck.RATIO_POWER[0] <= beta < 1
    assert selfcheck.ratio_power(pw[:10], yw[:10], np.full(10, 0.2)) == 1.0     # too few sits: no change


def test_accuracy_note_words():
    acc = {"weeks": 6, "best_hit": 0.35, "all_hit": 0.21, "sits": 120}
    note = selfcheck.accuracy_note(acc, "Any deer")
    assert "6 weeks" in note and "35%" in note and "21%" in note
    assert selfcheck.accuracy_note(None, "Buck") is None


# ------------------------------------------------------------------ the self-check and the API, on the demo data
@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "demo_db.py"), str(d), "--fake", "--days", "90", "--now", DEMO_NOW],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    return d


def _settings(d, **kw):
    return Settings(data_dir=d, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False, **kw)


def test_self_check_on_the_demo_shows_percentages(demo):
    con = db.connect(demo / "forecast.db")
    model = selfcheck.load(con)
    assert model and model["version"] == selfcheck.MODEL_VERSION
    deer = model["groups"]["deer_all"]
    assert deer["show_pct"] and deer["cal"] and deer["checked_hours"] >= selfcheck.MIN_CAL_HOURS
    assert deer["scores"]["bss"] > 0                                  # better than always saying the usual rate
    assert not selfcheck.due(con, datetime.fromisoformat(model["checked_at"]) + timedelta(hours=1))
    assert selfcheck.due(con, datetime.fromisoformat(model["checked_at"]) + selfcheck.EVERY)
    f = forecast.latest(con)
    a = f["animals"]["deer_all"]
    assert a["show_pct"] and a["calibrated"] and a["pct_note"] is None
    # how often it was right: from the self-check's replay, in the approved words
    acc = model["groups"]["deer_all"]["accuracy"]
    assert a["accuracy_note"] == (f"Checked against your last {acc['weeks']} weeks of photos: the sits it rated best had a "
                                  f"deer visit {round(100 * acc['best_hit'])}% of the time, against "
                                  f"{round(100 * acc['all_hit'])}% for a usual sit.")
    assert a["usual_sit"] > a["usual"] > 0 and 0.5 <= a["sit_k"] <= 1.5
    assert all(w["p"] is not None and w["pct"] == max(1, min(99, round(100 * w["p"]))) for w in a["windows"])
    assert all("_p" not in w for w in a["windows"])
    # the window contract the web app and the CheapHunter app both show as sent (docs/api.md)
    for w in a["windows"] + [x for b in f["properties"] for g in b["animals"].values() for x in g["windows"]]:
        assert {"start", "end", "p", "pct", "ratio"} <= set(w) and "_p" not in w
    assert a["model"]["feats"] == model["groups"]["deer_all"]["config"]["feats"]
    assert f["self_check"]["groups"]["deer_all"]["show_pct"] is True


def test_no_self_check_yet_sends_p_null(demo, tmp_path):
    """Before the first self-check (a new server), every hour and sit has p: null (older apps drop them) and the
    note says why; ratio and q still rank and color them."""
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    with con:
        con.execute("DELETE FROM meta WHERE key = ?", (selfcheck.MODEL_META,))
    f = forecast.build(con, _settings(tmp_path))
    a = f["animals"]["deer_all"]
    # the first check is on its way: the note says so, with about how long it takes
    eta = f["self_check"]["eta_minutes"]
    assert f["self_check"]["pending"] is True and eta >= 1
    assert a["show_pct"] is False and a["pct_note"] == forecast.PCT_CHECKING.format(n=eta) and a["accuracy_note"] is None
    assert a["pct_note"].startswith("Checking the forecast against your photos… (about ") and a["pct_reason"] == "checking"
    assert a["windows"] and all(w["p"] is None and w["pct"] is None and w["ratio"] > 0 for w in a["windows"])
    assert all(h["p"] is None and h["q"] in (1, 2, 3, 4, 5) for h in a["hours"])
    assert a["windows"][0]["ratio"] >= a["windows"][-1]["ratio"]
    for b in f.get("properties") or []:
        for g in b["animals"].values():
            assert all(w["p"] is None for w in g["windows"]) and all(h["p"] is None for h in g["hours"])


def test_season_dates_are_used_only_if_they_help(demo, tmp_path):
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    model = selfcheck.run(con, _settings(tmp_path, rut_peak="11-10", season_opener="11-15"))
    assert model["season_dates"] is True
    for g in model["groups"].values():
        assert {M.config_key(M.DEFAULT), M.config_key(M.RECENT), M.config_key(M.SIMPLE), g["base"]} <= set(g["tried"])
        assert [x["key"] for x in g["factors"]] == list(M.FACTORS)
        for x in g["factors"]:
            assert x["in_use"] == M.has_factor(g["config"], x["key"]) and x["verdict"] in ("helps", "no_help", "unclear", "no_data")
        if any(f in M.DATED_FEATS for f in g["config"]["feats"]):          # kept: it beat the setup without them by the margin
            assert g["scores"]["brier"] < g["tried"][g["base"]]["brier"] * (1 - selfcheck.MARGIN)


# ------------------------------------------------------------------ the season-date settings (web app, API, .env)
def test_season_date_settings(service, monkeypatch):
    from fastapi.testclient import TestClient
    from chforecast.api import create_app
    A = {"X-API-Token": "test-token"}
    client = TestClient(create_app(service))
    assert client.get("/web/api/admin/settings", headers=A).json()["values"]["rut_peak"] == ""
    for bad in ("13-01", "11/10", "soon"):
        assert client.put("/web/api/admin/settings", headers=A, json={"rut_peak": bad}).status_code == 422
    asked = []
    monkeypatch.setattr(service, "request_selfcheck", lambda urgent=False: asked.append(urgent))
    r = client.put("/web/api/admin/settings", headers=A, json={"rut_peak": "11-5", "season_opener": "2026-11-15"})
    assert r.status_code == 200, r.text
    assert (service.settings.rut_peak, service.settings.season_opener) == ("11-05", "11-15") and asked
    assert M.season_dates(service.settings) == {"rut": (11, 5), "opener": (11, 15)}
    assert client.put("/web/api/admin/settings", headers=A, json={"rut_peak": ""}).status_code == 200
    assert service.settings.rut_peak == "" and M.season_dates(service.settings)["rut"] is None
    monkeypatch.setenv("RUT_PEAK", "11-10")
    monkeypatch.setenv("SEASON_OPENER", "not a date")
    s = Settings.from_env()
    assert (s.rut_peak, s.season_opener) == ("11-10", "")


def test_self_check_thread_runs_saves_and_rebuilds(service, monkeypatch):
    import threading
    from chforecast import service as svc_mod
    monkeypatch.setattr(svc_mod, "SELFCHECK_DELAY", 99)
    monkeypatch.setattr(selfcheck, "FIRST_DELAY_S", 0)            # no check yet: the first one starts at once
    done = threading.Event()
    monkeypatch.setattr(selfcheck, "run", lambda con, s: {"version": selfcheck.MODEL_VERSION,
                                                          "checked_at": db.now_local(s.zone), "groups": {}})
    monkeypatch.setattr(service, "request_forecast", lambda: (service._stop.set(), done.set()))
    t = threading.Thread(target=service._selfcheck_loop, daemon=True)
    t.start()
    assert done.wait(10)
    service._selfcheck_wake.set()
    t.join(5)
    assert not t.is_alive()
    assert selfcheck.load(service.reader())["version"] == selfcheck.MODEL_VERSION
    assert not selfcheck.due(service.reader())


def test_first_check_after_an_upgrade_runs_at_once_even_with_photos_queued(service, monkeypatch):
    """The first start after the upgrade (no model of this version): the check runs within seconds, without waiting
    for queued photos, so a server with weeks of photos has calibrated percentages within minutes."""
    import threading
    from chforecast import pipeline, service as svc_mod
    monkeypatch.setattr(svc_mod, "SELFCHECK_DELAY", 99)
    monkeypatch.setattr(selfcheck, "FIRST_DELAY_S", 0)
    monkeypatch.setattr(pipeline, "queue_counts", lambda con: {"queued": 500})
    with service.writer() as con:                                   # an older version's model: not this version's
        db.set_meta(con, selfcheck.MODEL_META, json.dumps({"version": selfcheck.MODEL_VERSION - 1, "groups": {}}))
    assert selfcheck.load(service.reader()) is None and selfcheck.due(service.reader())
    ran = threading.Event()
    monkeypatch.setattr(selfcheck, "run", lambda con, s: {"version": selfcheck.MODEL_VERSION,
                                                          "checked_at": db.now_local(s.zone), "groups": {}})
    monkeypatch.setattr(service, "request_forecast", lambda: (service._stop.set(), ran.set()))
    t = threading.Thread(target=service._selfcheck_loop, daemon=True)
    t.start()
    assert ran.wait(10)
    service._selfcheck_wake.set()
    t.join(5)
    assert selfcheck.load(service.reader())["version"] == selfcheck.MODEL_VERSION


def test_later_checks_wait_for_queued_photos(service, monkeypatch):
    import threading
    from chforecast import pipeline, service as svc_mod
    with service.writer() as con:
        selfcheck.save(con, {"version": selfcheck.MODEL_VERSION, "checked_at": "2000-01-01T00:00:00", "groups": {},
                             "setup": selfcheck.setup_mark(con, service.settings)})
    monkeypatch.setattr(selfcheck, "FIRST_DELAY_S", 0)
    monkeypatch.setattr(svc_mod, "SELFCHECK_QUEUE_LOOK", 0.4)
    monkeypatch.setattr(pipeline, "queue_counts", lambda con: {"queued": 500})
    calls = []
    monkeypatch.setattr(selfcheck, "run", lambda con, s: calls.append(1) or {"version": selfcheck.MODEL_VERSION,
                                                                              "checked_at": db.now_local(s.zone), "groups": {}})
    t = threading.Thread(target=service._selfcheck_loop, daemon=True)
    t.start()
    import time
    time.sleep(0.15)
    assert not calls                                                  # waiting for the photos
    t.join(2)                                    # it runs anyway at its next look: the queue isn't getting shorter
    service._stop.set()
    service._selfcheck_wake.set()
    t.join(5)
    assert calls


def test_an_older_versions_stored_forecast_never_shows_its_percentages(demo, tmp_path):
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    f = forecast.latest(con)
    old = json.loads(json.dumps(f))
    del old["self_check"]                                             # as an older version stored it
    for a in old["animals"].values():
        for k in ("show_pct", "pct_note", "accuracy_note"):
            a.pop(k, None)
    with con:
        con.execute("UPDATE forecasts SET payload = ? WHERE selection = ''", (json.dumps(old),))
    for got in (forecast.latest(con), forecast.get(con, _settings(tmp_path))):
        a = got["animals"]["deer_all"]
        assert a["show_pct"] is False and a["pct_note"].startswith("Checking the forecast")
        assert all(x["p"] is None and x["pct"] is None for x in a["windows"] + a["hours"])
        assert all(w["ratio"] for w in a["windows"])                  # ranking and words still work
        assert got["self_check"]["pending"] is True


# ------------------------------------------------------------------ batchy data: an SD card pulled late, a motion-only camera
def test_waiting_until_marks_a_camera_whose_photos_havent_arrived():
    end = datetime(2026, 12, 20, 18, 30)
    assert M.waiting_until(end, {"a": end, "b": end - timedelta(hours=30)}) is None          # still reporting
    # the SD-card camera stopped 10 days before the cellular one's last photo: its card hasn't been pulled
    assert M.waiting_until(end, {"a": end, "b": datetime(2026, 12, 10, 7, 40)}) == datetime(2026, 12, 10, 7)
    # silent for longer than PENDING_DAYS: taken down, its hours aren't waited for
    assert M.waiting_until(end, {"a": end, "b": end - timedelta(days=M.PENDING_DAYS + 1)}) is None


def test_a_motion_only_camera_counts_quiet_hours_while_it_reports():
    t0 = datetime(2026, 11, 1, 6, 10)
    on = M.active_hours([t0, t0 + timedelta(hours=50), t0 + timedelta(hours=200)])
    assert t0.replace(minute=0) + timedelta(hours=25) in on        # 50 h between photos: watched, no visit
    assert t0.replace(minute=0) + timedelta(hours=120) not in on   # 150 h: off (a dead battery, a full card)
    assert max(on) < t0 + timedelta(hours=201)                     # nothing counted after the last photo


def test_unpulled_card_is_left_out_then_a_late_dump_checks_again(demo, tmp_path):
    """Two cameras at one property: the cellular one keeps reporting, the SD-card one's last 3 weeks haven't arrived.
    Those weeks are left out of the fit and the self-check (they'd look watched with its visits missing); when the
    card is pulled the photos come in older than the check's newest photo, and the check is due again."""
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = _settings(tmp_path)
    pid = con.execute("SELECT property_id FROM cameras GROUP BY property_id HAVING count(*) > 1 ORDER BY 1 "
                      "LIMIT 1").fetchone()[0]
    # the SD-card camera is the property's busy one (a sparse motion-only camera going quiet isn't waited for)
    cam = con.execute("SELECT p.camera FROM photos p JOIN cameras c ON c.camera = p.camera WHERE c.property_id = ? "
                      "GROUP BY p.camera ORDER BY count(*) DESC LIMIT 1", (pid,)).fetchone()[0]
    last = db.parse_ts(con.execute("SELECT max(ts) FROM photos WHERE camera IN (SELECT camera FROM cameras WHERE "
                                   "property_id = ?)", (pid,)).fetchone()[0])
    cut = (last - timedelta(days=21)).strftime("%Y-%m-%dT%H:%M:%S")
    con.execute("PRAGMA foreign_keys = OFF")      # the card's photos are taken out whole (their detections stay)
    with con:
        con.execute("CREATE TABLE card AS SELECT * FROM photos WHERE camera = ? AND ts >= ?", (cam, cut))
        con.execute("CREATE TABLE card_s AS SELECT * FROM sightings WHERE camera = ? AND ts >= ?", (cam, cut))
        con.execute("DELETE FROM sightings WHERE camera = ? AND ts >= ?", (cam, cut))
        con.execute("DELETE FROM photos WHERE camera = ? AND ts >= ?", (cam, cut))
    props = M.gather(con, s, {r[0] for r in con.execute("SELECT camera FROM cameras")})
    p = next(x for x in props if x.pl.property_id == pid)
    assert p.until is not None and p.until <= db.parse_ts(cut) and max(p.act) > p.until + timedelta(days=14)
    groups = forecast.group_defs({r[0] for r in con.execute("SELECT DISTINCT label FROM sightings")})
    T, P, *_ = selfcheck.flatten(props, groups, timedelta(minutes=s.visit_gap_minutes))
    assert not any(pp == pid and t > p.until for t, pp in zip(T, P))       # not checked until the card arrives
    selfcheck.save(con, selfcheck.run(con, s))
    model = selfcheck.load(con)
    assert model["photo_max_id"] and not selfcheck.due(con, datetime.fromisoformat(model["checked_at"]) + timedelta(hours=1))
    f = forecast.build(con, s)
    assert f["animals"]["deer_all"]["windows"]                              # the forecast still covers that property
    with con:       # the card is pulled: its photos are added (new rows), taken before the check's newest photo
        cols = [r[1] for r in con.execute("PRAGMA table_info(photos)") if r[1] != "photo_id"]
        con.execute(f"INSERT INTO photos ({','.join(cols)}) SELECT {','.join(cols)} FROM card")
    assert selfcheck.late_photos(con, model)
    assert selfcheck.due(con, datetime.fromisoformat(model["checked_at"]) + timedelta(hours=1))


def test_the_calibration_limit_allows_for_chance_on_a_small_test_set():
    rng = np.random.default_rng(3)
    small = rng.uniform(0.05, 0.4, 60)
    big = rng.uniform(0.05, 0.4, 20000)
    # 60 sits: a forecast that is exactly right is often more than 8 points off by chance alone
    assert selfcheck.chance_ece(small, selfcheck.SIT_BINS) > selfcheck.MAX_SIT_ECE
    assert selfcheck.limit(selfcheck.MAX_SIT_ECE, small, selfcheck.SIT_BINS) == selfcheck.chance_ece(small, selfcheck.SIT_BINS)
    assert selfcheck.limit(selfcheck.MAX_SIT_ECE, big, selfcheck.SIT_BINS) == selfcheck.MAX_SIT_ECE
    assert selfcheck.chance_ece(small) == selfcheck.chance_ece(small)          # repeatable
    assert selfcheck.chance_ece([]) == 0.0


def test_no_percentage_says_the_real_reason(demo, tmp_path):
    import shutil
    from tests.conftest import sorter_tested
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    model = selfcheck.load(con)
    model["groups"]["deer_all"].update(show_pct=False, range=None)   # checked, found off, no honest range
    model["groups"].pop("doe", None)                         # not checked yet: too few weeks
    selfcheck.save(con, model)
    sorter_tested(tmp_path)
    a = forecast.build(con, _settings(tmp_path))["animals"]
    assert a["deer_all"]["pct_reason"] == "not_reliable" and a["deer_all"]["pct_note"] == forecast.PCT_NOTE_OFF
    assert a["deer_all"]["pct_note"] == "No % yet: on your photos, the forecast’s percentages were too far off."
    assert a["doe"]["pct_reason"] == "more_weeks" and a["doe"]["pct_note"].startswith("No % yet: checking it takes a few more weeks")
    assert a["buck"]["pct_reason"] is None and a["buck"]["show_pct"]
    assert not any("Not enough data" in (x["pct_note"] or "") for x in a.values())


def test_a_check_stored_before_the_calibration_changed_is_run_again(demo, tmp_path):
    """v0.1.40 changed the calibration but kept MODEL_VERSION 2, so an upgraded server kept v0.1.39's check (Any deer
    'Not reliable yet', every top sit 'about usual') for up to a day. A check stored by version 2 is now ignored:
    the forecast says Checking… and the check is due at once."""
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    old = selfcheck.load(con)
    old["version"] = 2
    old.pop("photo_max_id", None)
    old.pop("photo_max_ts", None)
    selfcheck.save(con, old)
    assert selfcheck.MODEL_VERSION >= 3 and selfcheck.load(con) is None and selfcheck.due(con)
    a = forecast.build(con, _settings(tmp_path))["animals"]["deer_all"]
    assert a["pct_reason"] == "checking" and not a["show_pct"]


def _empty_first_check(con, zone):
    """What a new server stores: its first check runs within seconds of the first start, on no photos at all."""
    selfcheck.save(con, {"version": selfcheck.MODEL_VERSION, "checked_at": db.now_local(zone), "groups": {},
                         "season_dates": False, "photo_max_id": None, "photo_max_ts": None})


def test_a_first_import_after_the_empty_first_check_checks_again(demo, tmp_path):
    """A fresh install: the first check ran on an empty server, then a whole season was imported. Before, the check
    waited a day (late_photos needs a photo mark) and every card said "More weeks needed" with a season of photos
    in. Now the check is due at once and the cards say Checking… until it has run."""
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = _settings(tmp_path)
    _empty_first_check(con, s.zone)
    assert selfcheck.outdated(con, selfcheck.load(con)) and selfcheck.due(con)
    f = forecast.build(con, s)
    assert f["self_check"]["pending"] and f["self_check"]["eta_minutes"] >= 1
    a = f["animals"]["deer_all"]
    assert a["pct_reason"] == "checking" and not a["show_pct"] and a["pct_note"].startswith("Checking")
    assert not any(x["pct_reason"] == "more_weeks" for x in f["animals"].values())
    selfcheck.save(con, selfcheck.run(con, s))
    assert not selfcheck.due(con)
    f = forecast.build(con, s)
    assert not f["self_check"].get("pending") and f["animals"]["deer_all"]["show_pct"]


def test_a_few_new_photos_dont_make_the_check_out_of_date(demo, tmp_path):
    """Photos trickle in every day: the daily check is enough. Only a batch at least as big as what was checked (and
    GROW_MIN or more) makes it run early; a % found reliable stays shown while it waits."""
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = _settings(tmp_path)
    model = selfcheck.load(con)
    n = con.execute("SELECT count(*) FROM photos WHERE status = 'done' AND ts IS NOT NULL").fetchone()[0]
    assert n > selfcheck.GROW_MIN
    # pretend the check saw only the oldest few photos: everything since is a batch far bigger than what it saw
    few = con.execute("SELECT photo_id, ts FROM photos WHERE status = 'done' AND ts IS NOT NULL ORDER BY ts, photo_id "
                      "LIMIT 1 OFFSET 20").fetchone()
    early = dict(model, photo_max_id=few[0], photo_max_ts=few[1], photo_count=21)
    assert not selfcheck.grown(con, model)
    assert selfcheck.grown(con, early)
    # the same from a check stored before v0.1.43 (no count: by row id)
    old = {k: v for k, v in early.items() if k != "photo_count"}
    assert selfcheck.grown(con, dict(old, photo_max_id=min(r[0] for r in con.execute(
        "SELECT photo_id FROM photos WHERE status = 'done' ORDER BY photo_id LIMIT 21"))))
    # nearly everything checked: a handful newer is not out of date
    assert not selfcheck.grown(con, dict(model, photo_count=n - 10))
    # an empty server's check, then fewer than GROW_MIN photos: not out of date by growth (a first week is honestly
    # "more weeks needed")
    con2 = db.init(tmp_path / "small.db")
    _empty_first_check(con2, s.zone)
    assert not selfcheck.grown(con2, selfcheck.load(con2))
    # a check that was out of date but showed a %: the % stays until the check runs again
    selfcheck.save(con, early)
    f = forecast.build(con, s)
    assert f["self_check"]["pending"] and f["animals"]["deer_all"]["show_pct"]


def test_the_daily_check_ignores_the_process_clock_zone(demo, tmp_path, monkeypatch):
    """In Docker the process runs in UTC while the owner picks a time zone in Settings; checked_at is in the owner's
    zone. due() compared it with the process's local clock, so a zone ahead of the process (or one changed in
    Settings) made the check run at every look (every 10 minutes) or hours early. It now uses checked_utc."""
    import shutil
    from datetime import timezone
    from zoneinfo import ZoneInfo
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    model = selfcheck.load(con)
    assert "checked_utc" in selfcheck.run(con, _settings(tmp_path))
    ahead = clock.now(ZoneInfo("Pacific/Kiritimati")).replace(tzinfo=None).isoformat(timespec="seconds")
    utc = clock.now(timezone.utc).isoformat(timespec="seconds")
    selfcheck.save(con, dict(model, checked_at=ahead, checked_utc=utc))
    assert not selfcheck.due(con)
    day_ago = (clock.now(timezone.utc) - selfcheck.EVERY - timedelta(minutes=1)).isoformat(timespec="seconds")
    selfcheck.save(con, dict(model, checked_at=ahead, checked_utc=day_ago))
    assert selfcheck.due(con)
    # junk in the stored check: due (runs again), never a crash
    for bad in ("not a date", 12, None):
        selfcheck.save(con, dict(model, checked_utc=bad, checked_at="Feb 30"))
        assert selfcheck.due(con)
    # a check stored by v0.1.42 (no checked_utc) still works from checked_at
    m = dict(model)
    m.pop("checked_utc", None)
    m["checked_at"] = clock.now().isoformat(timespec="seconds")
    selfcheck.save(con, m)
    assert not selfcheck.due(con)


def test_photos_done_after_the_check_with_older_row_ids_check_again(demo, tmp_path):
    """The worker takes queued photos by path, not by row, and a merge or a requeue finishes photos that keep their
    old rows: photos queued before the check and done after it had row ids below the check's newest, so the row id
    test never saw them (an SD card's older photos, models installed after the first check). The check now keeps
    how many photos it saw."""
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = _settings(tmp_path)
    ids = [r[0] for r in con.execute("SELECT photo_id FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                                     "ORDER BY ts LIMIT 30")]
    q = ",".join("?" * len(ids))
    with con:
        con.execute(f"UPDATE photos SET status = 'queued' WHERE photo_id IN ({q})", ids)
    model = selfcheck.run(con, s)
    selfcheck.save(con, model)
    assert model["photo_count"] > 0 and not selfcheck.due(con)
    with con:       # processed now: old photos, old rows
        con.execute(f"UPDATE photos SET status = 'done' WHERE photo_id IN ({q})", ids)
    assert max(ids) < model["photo_max_id"]
    assert selfcheck.late_photos(con, model) and selfcheck.due(con)
    # junk or a missing count (a check before v0.1.43): the row id test, as before, never a crash
    for bad in (None, -1, "12", 1.5):
        m = dict(model, photo_count=bad)
        assert selfcheck.late_photos(con, m) is False and selfcheck.grown(con, m) is False
    # a count that is right, and nothing new: not out of date
    selfcheck.save(con, selfcheck.run(con, s))
    assert not selfcheck.outdated(con, selfcheck.load(con)) and not selfcheck.due(con)


# ------------------------------------------------------------------ held-out weeks: the latest weeks, parts, sparse cameras
def _fold(cut, said, seen, n=40):
    pw = np.full(n, said)
    yw = np.zeros(n)
    yw[: round(seen * n)] = 1
    return {"cut": cut, "pw": pw, "yw": yw}


def test_the_latest_weeks_must_each_come_close():
    d = datetime(2026, 11, 4)
    good = [_fold(d, .2, .2), _fold(d + timedelta(days=7), .25, .2), _fold(d + timedelta(days=14), .2, .25)]
    r = selfcheck.recent_check(good)
    assert r["ok"] and r["weeks"] == 2 and len(r["each"]) == 2
    # a rut week then the quiet after it average out (said 32, seen 30), but each was far off: hidden
    burst = good[:1] + [_fold(d + timedelta(days=7), .3, .55), _fold(d + timedelta(days=14), .34, .05)]
    r = selfcheck.recent_check(burst)
    assert not r["ok"] and abs(r["said"] - r["seen"]) < selfcheck.MAX_SIT_ECE
    assert selfcheck.recent_check([]) is None
    # a short last week (few sits) gets a wider tolerance: chance alone moves its average a lot
    short = good[:2] + [_fold(d + timedelta(days=14), .2, .4, n=6)]
    assert selfcheck.recent_check(short)["ok"]


def test_a_sparse_motion_only_camera_going_quiet_doesnt_freeze_the_property():
    t0 = datetime(2026, 10, 1)
    busy = [(t0 + timedelta(hours=3 * i), {"camera": "sd"}) for i in range(400)]          # every 3 h for 50 days
    sparse = [(t0 + timedelta(days=d), {"camera": "cell"}) for d in (1, 5, 9)]           # then silent for weeks
    Pp = sorted(busy + sparse, key=lambda x: x[0])
    last = {"sd": busy[-1][0], "cell": sparse[-1][0]}
    main = M.main_cameras(Pp, {}, last)
    assert main == {"sd"}
    assert M.waiting_until(busy[-1][0], last, main) is None              # the SD camera's hours stay in
    # the SD camera stops (card not pulled) while the cellular one keeps sending: that one waits
    last2 = {"sd": t0 + timedelta(days=20), "cell": busy[-1][0]}
    Pp2 = [x for x in busy if x[0] <= last2["sd"]] + [(busy[-1][0] - timedelta(days=d), {"camera": "cell"}) for d in range(10)]
    Pp2.sort(key=lambda x: x[0])
    assert M.waiting_until(busy[-1][0], last2, M.main_cameras(Pp2, {}, last2)) == last2["sd"]


def test_a_selection_of_part_of_the_cameras_gets_no_percentage(demo, tmp_path):
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = _settings(tmp_path)
    assert forecast.build(con, s)["animals"]["deer_all"]["show_pct"]
    one = con.execute("SELECT min(camera) FROM cameras").fetchone()[0]
    a = forecast.build(con, s, cameras=[one])["animals"].get("deer_all")
    if a:                                                   # enough visits on that camera alone for a forecast
        # round 4 (R4-3): the whole passed, so the reason is "part" (no % for a part by design), not "not reliable"
        assert not a["show_pct"] and a["pct_note"] == forecast.PCT_NOTE_PART and a["pct_reason"] == "part"
        assert all(w["pct_reason"] == "part" for w in a["windows"])
        assert all(w["p"] is None for w in a["windows"])


def test_off_lately_says_what_it_said_and_what_happened(demo, tmp_path):
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    model = selfcheck.load(con)
    rg = dict(model["groups"]["deer_all"]["range"])
    assert model["groups"]["deer_all"]["pooled_ok"] and rg["ok"]
    # too wide to help: no range
    model["groups"]["deer_all"].update(show_pct=False, recent={"weeks": 2, "said": 0.32, "seen": 0.06, "ok": False},
                                       range=dict(rg, half=0.38, ok=False))
    selfcheck.save(con, model)
    a = forecast.build(con, _settings(tmp_path))["animals"]["deer_all"]
    assert a["pct_reason"] == "not_reliable" and "said about 32% for a sit and 6% happened" in a["pct_note"]
    assert a["pct_note"].endswith("too far off.") and not a["show_range"]
    assert all(w["pct_low"] is None and w["pct"] is None for w in a["windows"])
    assert "Not enough data" not in a["pct_note"]
    # a range that held: each sit gets its chance give or take the largest weekly miss, whole percents 1..99
    model["groups"]["deer_all"]["range"] = rg
    selfcheck.save(con, model)
    a = forecast.build(con, _settings(tmp_path))["animals"]["deer_all"]
    assert a["show_range"] and a["range"]["half_pts"] == round(100 * rg["half"]) and a["pct_reason"] == "not_reliable"
    assert a["pct_note"].startswith("A range, not one %: deer activity swings a lot week to week")
    for w in a["windows"]:
        assert w["p"] is None and w["pct"] is None and 1 <= w["pct_low"] < w["pct_high"] <= 99
        assert w["pct_high"] - w["pct_low"] <= 2 * a["range"]["half_pts"] + 1
    # a part of the cameras: no range either (checked together only)
    one = con.execute("SELECT min(camera) FROM cameras").fetchone()[0]
    part = forecast.build(con, _settings(tmp_path), cameras=[one])["animals"].get("deer_all")
    assert part is None or (not part["show_range"] and part["pct_note"] == forecast.PCT_NOTE_PART)


def test_range_half_width_and_coverage_on_junk_and_sparse_weeks():
    d = datetime(2026, 10, 1)
    fl = [_fold(d + timedelta(days=7 * i), .2, x) for i, x in enumerate((.2, .15, .25, .2, .6, .2))]
    r = selfcheck.range_check(fl)
    assert r["weeks"] == 6 and abs(r["half"] - 0.4) < 0.03         # the burst week (60% seen, 20% said)
    assert r["tested_weeks"] == 2 and r["held"] == 1 and not r["ok"]  # the burst wasn't inside the range before it
    assert selfcheck.range_check(fl[:3]) is None                   # too few weeks
    tiny = [_fold(d + timedelta(days=7 * i), .2, .2, n=4) for i in range(8)]
    assert selfcheck.range_check(tiny) is None                     # weeks with too few sits don't count
    flat = [_fold(d + timedelta(days=7 * i), .2, .2) for i in range(8)]
    assert selfcheck.range_check(flat)["half"] == selfcheck.RANGE_FLOOR and selfcheck.range_check(flat)["ok"]


# ------------------------------------------------------------------ a sit's past record
def _ran(days, start=datetime(2026, 11, 1), hours=range(5, 20)):
    p = _prop()
    p.act = [start + timedelta(days=d, hours=h) for d in range(days) for h in hours]
    p.act_days = sorted({h.date() for h in p.act})
    return p


def test_past_record_counts_real_days_only():
    p = _ran(10)
    h0 = datetime(2026, 11, 20, 6)
    seen = {datetime(2026, 11, d, 7) for d in (2, 5, 9)} | {datetime(2026, 11, 3, 12)}   # noon: another slot
    r = forecast.past_record(p, seen, h0)
    assert (r["record_hits"], r["record_sits"], r["record_reason"]) == (3, 10, None)
    # 10 days of photos, the last 10 days before the sit: the last 4 weeks lead, the season's count beside it
    assert r["record_basis"] == "Seen on 3 of the 10 days your cameras ran 6–8 AM in the 4 weeks through Nov 10."
    assert (r["record_period"], r["record_through"]) == ("recent", "2026-11-10")
    assert (r["season_hits"], r["season_sits"], r["season_basis"]) == (3, 10, "This season: 3 of 10 days.")
    assert forecast.past_record(p, set(), h0)["record_hits"] == 0                # zero visits: 0 of 10, still shown
    p.act = [h for h in p.act if not (h.day in (4, 6) and h.hour == 7)]          # a camera off for an hour: no sit
    assert forecast.past_record(p, seen, h0)["record_sits"] == 8
    p.until = datetime(2026, 11, 5, 23)                                           # waiting camera: later days wait
    r = forecast.past_record(p, seen, h0)                                         # Nov 1, 2, 3 and 5
    assert r["record_sits"] == 4 and r["record_period"] == "season"               # under 7 recent days: the season's
    assert r["record_basis"] == "Seen on 2 of the 4 past days your cameras ran 6–8 AM this season, through Nov 5."
    assert forecast.past_record(p, seen, datetime(2026, 11, 3, 6))["record_sits"] is None   # only past days count


def test_past_record_needs_three_sits_and_says_why():
    r = forecast.past_record(_ran(2), {datetime(2026, 11, 1, 7)}, datetime(2026, 11, 20, 17))
    assert r["record_sits"] is None and r["record_hits"] is None and r["record_basis"] is None
    assert r["record_reason"] == "Only 2 past days with your cameras running 5–7 PM this season: a record takes 3."
    assert forecast.past_record(_prop(), set(), datetime(2026, 11, 20, 6))["record_reason"].startswith("Only 0 past")
    r = forecast.past_record(_ran(1), set(), datetime(2026, 11, 20, 11))
    assert r["record_reason"] == "Only 1 past day with your cameras running 11 AM–1 PM this season: a record takes 3."


def test_past_record_counts_the_whole_season_with_a_rut_date():
    p = _ran(40, start=datetime(2026, 10, 15))
    p.dates = {"rut": (11, 15), "opener": None}
    seen = {datetime(2026, 10, 16, 7), datetime(2026, 11, 14, 7), datetime(2026, 11, 16, 7)}
    r = forecast.past_record(p, seen, datetime(2026, 11, 20, 6))
    # the season's count is every countable day before the sit (Oct 15 - Nov 19), not only the peak rut's; the last
    # 4 weeks are the last 28 of them (Oct 23 - Nov 19)
    assert (r["season_hits"], r["season_sits"]) == (3, 36) and r["season_basis"] == "This season: 3 of 36 days."
    assert (r["record_hits"], r["record_sits"], r["record_period"]) == (2, 28, "recent")
    assert r["record_basis"] == "Seen on 2 of the 28 days your cameras ran 6–8 AM in the 4 weeks through Nov 19."


def test_every_sit_carries_its_record_and_headline(demo, tmp_path):
    import shutil
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    f = forecast.build(con, _settings(tmp_path))
    wins = [w for a in f["animals"].values() for w in a["windows"]]
    assert wins
    for w in wins:
        assert {"record_hits", "record_sits", "record_basis", "record_reason", "headline", "record_period",
                "record_through", "season_hits", "season_sits", "season_basis"} <= set(w)
        assert w["record_period"] in ("recent", "season", None) and (w["record_period"] is None) == (not w["record_sits"])
        assert w["headline"] == ("pct" if w["pct"] is not None else "record" if w["record_sits"] else "reason")
        if w["record_sits"]:
            assert 0 <= w["record_hits"] <= w["record_sits"] and w["record_sits"] >= forecast.RECORD_MIN_SITS
        else:
            assert w["record_reason"]
        if w["pct_low"] is not None:
            assert w["pct_high"] - w["pct_low"] <= 41                             # a range only when narrow
    cams = sorted(r[0] for r in con.execute("SELECT camera FROM cameras"))
    one = forecast.build(con, _settings(tmp_path), cameras={cams[0]})            # one camera: its own days only
    for g, a in one["animals"].items():
        for w in a["windows"]:
            assert w["headline"] in ("record", "reason") and w["pct"] is None   # a part selection: no %
            every = {x["start"]: x for x in f["animals"].get(g, {}).get("windows", [])}.get(w["start"])
            if w["record_sits"] and every and every["record_sits"]:
                assert w["record_sits"] <= every["record_sits"]                 # its own days, never more
    nowhere = forecast.build(con, Settings(data_dir=tmp_path, weather_enabled=False))   # no location, default zone
    assert all(w["headline"] in ("pct", "record", "reason") for a in nowhere["animals"].values() for w in a["windows"])
