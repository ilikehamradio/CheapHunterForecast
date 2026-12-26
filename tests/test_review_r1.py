"""Fixes for the round-3 review's findings (F1, F4-F7, F9, F13-F22). Made-up data only."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ F1: the suite collects from the repo root
def test_tests_import_each_other_as_a_package():
    """tests/ is a package: a bare `from test_x import y` (or conftest, oldschema) only works with tests/ itself on
    the path, and stops the whole suite at collection with the documented command."""
    bad = []
    for f in sorted((ROOT / "tests").glob("*.py")):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.match(r"\s*(from|import)\s+(test_\w+|conftest|oldschema|lagproxy)\b", line):
                bad.append(f"{f.name}:{n}: {line.strip()}")
    assert not bad, "import these as tests.<module>:\n" + "\n".join(bad)


def test_the_documented_command_collects_every_test_file():
    """`python -m pytest` from the repo root, as the README, HANDOFF.md and CI run it: no collection error, and every
    test file is in."""
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"], cwd=ROOT,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    seen = set(re.findall(r"^tests/(test_\w+\.py)::", r.stdout, re.M))
    files = {f.name for f in (ROOT / "tests").glob("test_*.py")}
    assert files - seen == set(), f"not collected: {sorted(files - seen)}"


# ------------------------------------------------------------------ shared helpers (made-up cameras and photos)
from datetime import datetime, timedelta  # noqa: E402

import pytest  # noqa: E402

from chforecast import fcmodel as M  # noqa: E402

ISO = "%Y-%m-%dT%H:%M:%S"
_n = [0]


def add_photo(con, camera, ts):
    _n[0] += 1
    t = ts.strftime(ISO)
    con.execute("INSERT OR IGNORE INTO cameras (camera, name, created_at) VALUES (?, ?, ?)", (camera, camera, t))
    return con.execute("INSERT INTO photos (path, size, status, camera, cam_time, ts, queued_at, processed_at) "
                       "VALUES (?, 1, 'done', ?, ?, ?, ?, ?)", (f"{camera}/r{_n[0]}.jpg", camera, t, t, t, t)).lastrowid


def season(con, camera, t0, days, hours=(6, 7, 17, 18), every=1):
    for d in days if not isinstance(days, int) else range(0, days, every):
        for h in hours:
            add_photo(con, camera, t0 + timedelta(days=d, hours=h))


def start(days_ago):
    return datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(days=days_ago)


def until(service, cams):
    with service.writer() as con:
        ps = M.gather(con, service.settings, set(cams))
    return ps[0].until if ps else "no hours"


# ------------------------------------------------------------------ F4: a camera that's gone doesn't hold the check
def test_a_new_camera_never_ends_the_wait_by_itself_and_the_owner_is_told_what_does(service):
    """Round 3 ruling (R3-1, R3-2): the old camera ran 40 days, a new camera id alone for the 68 days since. A newer
    camera never ends the wait by itself, however busy (an SD-card camera plus a cellular one put up after its last
    photo is the owner's own setup). So it waits, the owner is told what to do, and logging it ends the wait."""
    t0 = start(110)
    with service.writer() as con:
        season(con, "old", t0, range(40))
        season(con, "new", t0, range(40, 108))
        f = forecast.build(con, service.settings)
    assert until(service, {"old", "new"}) == t0 + timedelta(days=39, hours=18)
    assert f["fit_hint"] == "If you took that camera down, log it and the check catches up."
    assert forecast.for_guest(dict(f))["fit_hint"] is None              # a share key isn't given the owner's to-do
    with service.writer() as con:
        con.execute("INSERT INTO refills (ts, note, property_id, camera, kind) VALUES (?, '', 1, 'old', 'removed')",
                    ((t0 + timedelta(days=41)).strftime(ISO),))
        f = forecast.build(con, service.settings)
    assert until(service, {"old", "new"}) is None and f["fit_hint"] is None and f["fit_note"] is None


def test_the_busy_sd_camera_is_still_waited_for_while_a_motion_camera_runs_on(service):
    """The approved behavior stays: the busy SD-card camera stops (card not pulled), the sparse motion-only camera
    that was there all along keeps going. Waited for at 30 and at 100 days, not after 120."""
    for ago, waits in ((60, True), (130, True), (155, False)):
        t0 = start(ago)
        with service.writer() as con:
            con.execute("DELETE FROM photos")
            season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
            season(con, "cell", t0, range(0, ago - 1, 2), hours=(12,))
        got = until(service, {"sd", "cell"})
        assert (got is not None) == waits, (ago, got)
        if waits:
            assert got == (t0 + timedelta(days=29, hours=19))


@pytest.mark.parametrize("case, waits", [
    ("a new sparse camera", True),              # one photo every other day
    ("a new busy camera, 10 days in", True),
    ("a new busy camera, 20 days in", True),    # round 3 ruling: however busy and however long, it still waits
    ("a new camera's one burst", True),         # 200 photos in an hour, then nothing
    ("an equally busy camera from the start", True),   # it was always there: the stopped one is still out there
    ("a new busy camera up a week before", True),
    ("a cellular camera up a week after", True),       # the owner's own setup: SD card not pulled, cellular since
])
def test_a_new_camera_never_ends_the_wait(service, case, waits):
    total = {"a new busy camera, 10 days in": 51, "a new busy camera, 20 days in": 61}.get(case, 80)
    t0 = start(total)
    with service.writer() as con:
        season(con, "sd", t0, range(40))
        if case != "an equally busy camera from the start":
            season(con, "cell", t0, range(0, total - 1, 3), hours=(12,))     # the motion-only one, there all along
        if case == "a new sparse camera":
            season(con, "new", t0, range(41, total - 1, 2), hours=(9,))
        elif case.startswith("a new busy camera,"):
            season(con, "new", t0, range(41, total))
        elif case == "a new camera's one burst":
            for i in range(200):
                add_photo(con, "new", t0 + timedelta(days=45, seconds=15 * i))
        elif case == "an equally busy camera from the start":
            season(con, "twin", t0, range(total - 1))
        elif case == "a cellular camera up a week after":
            season(con, "new", t0, range(47, total), hours=(2, 5, 6, 7, 9, 12, 15, 17, 18, 19, 21, 23))
        else:
            season(con, "new", t0, range(34, total - 1))
    got = until(service, _cams(service))
    assert (got is not None) == waits, got
    if waits:
        assert got == t0 + timedelta(days=39, hours=18)                  # the busy camera's last photo


def _cams(service):
    return {r[0] for r in service.reader().execute("SELECT camera FROM cameras")}


def test_a_camera_that_was_removed_or_moved_away_holds_nothing(service):
    t0 = start(60)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, 59, 2), hours=(12,))
    assert until(service, {"sd", "cell"}) is not None
    with service.writer() as con:                       # moved to another property: this one no longer waits for it
        pid = con.execute("INSERT INTO properties (name, created_at) VALUES ('Back forty', '2026-01-01T00:00:00')").lastrowid
        con.execute("UPDATE cameras SET property_id = ? WHERE camera = 'sd'", (pid,))
        ps = {p.pl.property_id: p for p in M.gather(con, service.settings, {"sd", "cell"})}
    assert ps[1].until is None and ps[pid].until is None
    with service.writer() as con:                       # removed with its photos (a camera reset, a deleted folder)
        con.execute("DELETE FROM photos WHERE camera = 'sd'")
        con.execute("DELETE FROM cameras WHERE camera = 'sd'")
    assert until(service, {"cell"}) is None


def test_the_replaced_guess_is_gone():
    assert not hasattr(M, "replaced_cameras") and not hasattr(M, "REPLACED_MIN_DAYS")


# ------------------------------------------------------------------ F4: the owner can say a camera is gone
from fastapi.testclient import TestClient  # noqa: E402

from chforecast import selfcheck  # noqa: E402
from chforecast.api import create_app  # noqa: E402

ADMIN = {"Authorization": "Bearer test-token"}


def calls_of(service, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "request_forecast", lambda *a, **k: calls.append("forecast"))
    monkeypatch.setattr(service, "request_selfcheck",
                        lambda urgent=False: calls.append("selfcheck!" if urgent else "selfcheck"))
    return calls


def _sd_and_cell(service, ago=60):
    t0 = start(ago)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, ago - 1, 2), hours=(12,))
    return t0 + timedelta(days=29, hours=19)                 # the busy camera's last photo


def test_took_the_camera_down_ends_the_wait_at_once_and_deleting_it_brings_the_wait_back(service, monkeypatch):
    last = _sd_and_cell(service)
    client = TestClient(create_app(service))
    assert until(service, {"sd", "cell"}) == last
    with service.writer() as con:
        mark = selfcheck.setup_mark(con, service.settings)
    calls = calls_of(service, monkeypatch)
    r = client.post("/api/v1/refills", headers=ADMIN,
                    json={"ts": (last + timedelta(hours=1)).strftime(ISO), "camera": "sd", "kind": "removed"})
    assert r.status_code == 201, r.text
    assert calls == ["forecast", "selfcheck!"]               # built and checked again now, not at the daily check
    assert until(service, {"sd", "cell"}) is None
    with service.writer() as con:
        assert selfcheck.setup_mark(con, service.settings) != mark     # a stored check knows it's about the old hours
    del calls[:]
    assert client.delete(f"/api/v1/refills/{r.json()['refill_id']}", headers=ADMIN).status_code == 204
    assert calls == ["forecast", "selfcheck!"]
    assert until(service, {"sd", "cell"}) == last
    with service.writer() as con:
        assert selfcheck.setup_mark(con, service.settings) == mark


def test_took_it_down_needs_the_camera_and_other_visits_change_nothing(service, monkeypatch):
    last = _sd_and_cell(service)
    client = TestClient(create_app(service))
    calls = calls_of(service, monkeypatch)
    ts = (last + timedelta(hours=1)).strftime(ISO)
    r = client.post("/api/v1/refills", headers=ADMIN, json={"ts": ts, "kind": "removed"})
    assert r.status_code == 422 and "pick the camera you took down" in r.text
    r = client.post("/api/v1/refills", headers=ADMIN, json={"ts": ts, "kind": "removed", "camera": "nope"})
    assert r.status_code == 404
    for junk in ("gone", "REMOVED", "removed ", 7, None, ["removed"]):
        assert client.post("/api/v1/refills", headers=ADMIN,
                           json={"ts": ts, "camera": "sd", "kind": junk}).status_code == 422, junk
    assert calls == []
    # a card pull, a check, another camera taken down: the busy camera is still waited for
    for body in ({"camera": "sd", "kind": "card"}, {"camera": "sd", "kind": "check"}, {"camera": "sd"},
                 {"camera": "cell", "kind": "removed"}):
        assert client.post("/api/v1/refills", headers=ADMIN, json={"ts": ts, **body}).status_code == 201
    assert until(service, {"sd", "cell"}) == last


@pytest.mark.parametrize("when, ends", [
    (timedelta(days=-30), False),          # taken down a month before its last photo: it went back out since
    (timedelta(hours=-80), False),
    (timedelta(hours=-48), True),          # the time logged is rarely to the minute
    (timedelta(0), True),
    (timedelta(days=20), True),
])
def test_took_it_down_counts_only_from_about_its_last_photo(service, when, ends):
    last = _sd_and_cell(service)
    with service.writer() as con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'sd', 'removed')",
                    ((last + when).strftime(ISO),))
    assert (until(service, {"sd", "cell"}) is None) == ends


def test_a_camera_taken_down_that_goes_back_out_is_waited_for_again(service):
    last = _sd_and_cell(service, ago=90)
    with service.writer() as con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'sd', 'removed')",
                    (last.strftime(ISO),))
    assert until(service, {"sd", "cell"}) is None
    with service.writer() as con:                              # back out 10 days later, a card pulled 20 days on
        season(con, "sd", last + timedelta(days=10), range(20), hours=(5, 6, 7, 17, 18, 19))
    got = until(service, {"sd", "cell"})
    assert got is not None and got > last + timedelta(days=28)


def test_junk_in_the_visit_log_doesnt_break_the_forecast(service):
    last = _sd_and_cell(service)
    with service.writer() as con:
        for ts, cam in (("", "sd"), ("not a date", "sd"), ("2026-02-30T10:00:00", "sd"), ("9999-12-31T23:59:59", "ghost"),
                        ("2026-11-01T10:00:00+05:00", "ghost")):
            con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (99, ?, ?, 'removed')", (ts, cam))
        vkey, lp = {}, {"sd": last}
        assert M.taken_down(con, vkey, lp) == set()
        assert M.taken_down(con, {}, {}) == set()
        selfcheck.setup_mark(con, service.settings)            # hashes whatever is there


# ------------------------------------------------------------------ F6: a season date change rebuilds and checks at once
import shutil  # noqa: E402

from chforecast import db, forecast  # noqa: E402
from chforecast.config import Settings  # noqa: E402
from tests.test_forecast_accuracy import demo  # noqa: E402,F401  (the module's demo season)


@pytest.mark.parametrize("how", ["property", "server rut", "server opener", "reset"])
def test_a_season_date_change_rebuilds_and_checks_at_once(service, monkeypatch, how):
    """The reviewer's R1: with photos queued the plain request waited up to an hour and nothing rebuilt the
    forecast, so "no peak of the rut set ... Enter it in Settings" stayed after the owner entered it."""
    client = TestClient(create_app(service))
    if how == "reset":
        service.update_settings({"rut_peak": "11-10"})
    calls = calls_of(service, monkeypatch)
    if how == "property":
        r = client.patch("/api/v1/properties/1", headers=ADMIN, json={"rut_peak": "11-10"})
    elif how == "server rut":
        r = client.put("/web/api/admin/settings", headers=ADMIN, json={"rut_peak": "11-10"})
    elif how == "server opener":
        r = client.put("/web/api/admin/settings", headers=ADMIN, json={"season_opener": "11-21"})
    else:
        r = client.put("/web/api/admin/settings", headers=ADMIN, json={"rut_peak": ""})
    assert r.status_code == 200, r.text
    assert calls == ["forecast", "selfcheck!"], calls


def test_the_same_date_again_or_a_junk_date_checks_nothing(service, monkeypatch):
    client = TestClient(create_app(service))
    assert client.patch("/api/v1/properties/1", headers=ADMIN, json={"rut_peak": "11-10"}).status_code == 200
    calls = calls_of(service, monkeypatch)
    assert client.patch("/api/v1/properties/1", headers=ADMIN, json={"rut_peak": "11-10"}).status_code == 200
    assert "selfcheck!" not in calls and "selfcheck" not in calls
    del calls[:]
    for junk in ("02-30", "13-01", "soon", "11/10", 1110, ["11-10"], "0000-00-00"):
        r = client.patch("/api/v1/properties/1", headers=ADMIN, json={"rut_peak": junk})
        assert r.status_code == 422, (junk, r.text)
        r = client.put("/web/api/admin/settings", headers=ADMIN, json={"rut_peak": junk})
        assert r.status_code == 422, (junk, r.text)
    assert calls == []


def test_the_rut_note_goes_with_the_date_and_the_check_runs_with_photos_queued(service):
    """As on the owner's server: no location, defaults, photos still queued (no detector there to drain them)."""
    t0 = start(40)
    with service.writer() as con:
        season(con, "sd", t0, range(39))
        for i in range(34):
            con.execute("INSERT INTO photos (path, size, status, camera, queued_at) VALUES (?, 1, 'queued', 'sd', ?)",
                        (f"sd/q{i}.jpg", t0.strftime(ISO)))
        selfcheck.save(con, selfcheck.run(con, service.settings))
        assert not selfcheck.due(con, s=service.settings)
        note = [n for n in forecast.build(con, service.settings)["notes"] if "rut date" in n]
        assert note
    client = TestClient(create_app(service))
    ran = []
    real = selfcheck.run
    assert client.patch("/api/v1/properties/1", headers=ADMIN, json={"rut_peak": "11-10"}).status_code == 200
    assert service._selfcheck_urgent.is_set() and service._forecast_wanted.is_set()
    with service.writer() as con:
        assert selfcheck.due(con, s=service.settings)          # by the stored setup hash too: a restart keeps it
        f = forecast.build(con, service.settings)
        assert not [n for n in f["notes"] if "rut date" in n]
        assert f["self_check"]["pending"]
    _run_loop_once(service, ran, real)
    assert ran == [1]                                           # with 34 photos still queued
    with service.writer() as con:
        assert not selfcheck.due(con, s=service.settings)
        assert not forecast.build(con, service.settings)["self_check"].get("pending")


def _run_loop_once(service, ran, real, looks=1):
    """The self-check thread's loop for `looks` looks, without its waits (made-up clock: no sleeping in tests)."""
    import chforecast.service as S
    n = [0]

    def run(con, s):
        ran.append(1)
        return real(con, s)

    def wait(timeout=None):
        n[0] += 1
        if n[0] >= looks:
            service._stop.set()
        return False
    old = (selfcheck.run, service._selfcheck_wake.wait, S.SELFCHECK_DELAY, selfcheck.FIRST_DELAY_S)
    selfcheck.run, service._selfcheck_wake.wait = run, wait
    S.SELFCHECK_DELAY = selfcheck.FIRST_DELAY_S = 0
    try:
        service._selfcheck_loop()
    finally:
        selfcheck.run, service._selfcheck_wake.wait, S.SELFCHECK_DELAY, selfcheck.FIRST_DELAY_S = old
        service._stop.clear()


# ------------------------------------------------------------------ F15: between a setup change and the recheck
def test_a_forecast_built_before_the_setup_recheck_says_checking(demo, tmp_path):  # noqa: F811
    """The reviewer's R2."""
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False)
    m = selfcheck.load(con)
    m["setup"] = selfcheck.setup_mark(con, s)
    m["groups"]["deer_all"]["show_pct"] = False             # an animal the stored check found unreliable
    selfcheck.save(con, m)
    a = forecast.build(con, s)["animals"]["deer_all"]
    assert a["pct_reason"] == "not_reliable"                # the check is current: its verdict stands
    for change in ({"visit_gap_minutes": 45}, {"rut_peak": "11-10"}, {"season_opener": "11-21"}, {"tz": "America/Chicago"},
                   {"lat": 36.07, "lon": -84.87}):
        s2 = Settings(**{**dict(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45,
                                weather_enabled=False), **change})
        if "lat" in change:                                 # each property has a spot of its own: that's what moves
            con.execute("UPDATE properties SET lat = ?, lon = ?", (change["lat"], change["lon"]))
        assert selfcheck.due(con, s=s2), change             # the check will run again: the setup changed
        f = forecast.build(con, s2)
        assert f["animals"]["deer_all"]["pct_reason"] == "checking", change
        assert f["self_check"]["pending"] and f["self_check"]["eta_minutes"] >= 1
        con.rollback()
    # a season date that isn't one is no date: nothing to check again
    for junk in ("", "02-30", "soon", None):
        s3 = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False)
        s3.rut_peak = junk
        assert selfcheck.setup_mark(con, s3) == m["setup"], junk
    # a stored check from before the setup hash (or with junk there): it runs again, so the card says checking
    for junk in (None, "", 7, ["x"]):
        m2 = dict(m, setup=junk)
        selfcheck.save(con, m2)
        assert selfcheck.due(con, s=s) and forecast.build(con, s)["animals"]["deer_all"]["pct_reason"] == "checking"


# ------------------------------------------------------------------ F7, F21: the check runs when it says it will
import types  # noqa: E402

import chforecast.service as S  # noqa: E402
from chforecast import pipeline  # noqa: E402


class Loop:
    """The self-check thread's loop on a made-up clock: every wait moves the clock on by its timeout and calls
    step(look number) (to change the queue, ask for a check, …). No sleeping, no thread."""

    def __init__(self, service, monkeypatch, queue, step=None, looks=40, delays=True, first_wake=None, cap=None):
        self.t, self.ran, self.waits, self.queue, self.n = 1000.0, [], [], queue, 0
        monkeypatch.setattr(S, "time", types.SimpleNamespace(monotonic=lambda: self.t))
        monkeypatch.setattr(pipeline, "queue_counts", lambda con: {"queued": self.queue})
        if not delays:
            monkeypatch.setattr(S, "SELFCHECK_DELAY", 0)
            monkeypatch.setattr(selfcheck, "FIRST_DELAY_S", 0)
        real = selfcheck.run

        def run(con, s):
            self.ran.append(self.t - 1000.0)
            return real(con, s)

        def wait(timeout=None):
            if self.n == 0 and first_wake is not None:      # something wakes it before its first wait is over
                timeout = first_wake
            if cap is not None:        # the worker builds the forecast again after each batch, which wakes the loop
                timeout = min(timeout, cap)
            self.waits.append(timeout)
            self.t += timeout
            self.n += 1
            if step:
                step(self)
            if self.n >= looks:
                service._stop.set()
            return False
        monkeypatch.setattr(selfcheck, "run", run)
        monkeypatch.setattr(service._selfcheck_wake, "wait", wait)
        monkeypatch.setattr(service, "request_forecast", lambda: None)
        self.service = service

    def go(self):
        try:
            self.service._selfcheck_loop()
        finally:
            self.service._stop.clear()
        return self


def checked(service, days=40):
    """A server with a season of photos and a check that's up to date."""
    t0 = start(days)
    with service.writer() as con:
        season(con, "sd", t0, range(days - 1))
        selfcheck.save(con, selfcheck.run(con, service.settings))
        assert not selfcheck.due(con, s=service.settings)
    return t0


def late_card(service, t0, n=30):
    with service.writer() as con:                      # an SD card pulled late: photos older than the newest one
        for i in range(n):
            add_photo(con, "sd", t0 + timedelta(days=i % 20, hours=13, minutes=i))
        assert selfcheck.due(con, s=service.settings)


def test_a_late_card_is_checked_within_seconds_when_nothing_is_queued(service, monkeypatch):
    t0 = checked(service)
    late_card(service, t0)
    lp = Loop(service, monkeypatch, queue=0, looks=3, delays=False).go()
    assert lp.ran == [0.0]
    with service.writer() as con:
        assert not selfcheck.due(con, s=service.settings)


def test_photos_that_stay_queued_hold_the_check_for_one_short_look_only(service, monkeypatch):
    """The reviewer's walk: 34 photos that never leave the queue (no detection models there). Before: the check
    waited 6 looks of 10 minutes, every time, while the card said "about 1 min"."""
    t0 = checked(service)
    late_card(service, t0)
    lp = Loop(service, monkeypatch, queue=34, looks=4, delays=False).go()
    assert lp.ran == [S.SELFCHECK_QUEUE_LOOK], lp.ran
    assert lp.waits[0] == S.SELFCHECK_QUEUE_LOOK and lp.waits[1] == S.SELFCHECK_WAKE


def test_a_card_being_read_is_waited_for_then_checked_as_soon_as_its_in(service, monkeypatch):
    t0 = checked(service)
    late_card(service, t0)

    def step(lp):
        lp.queue = max(0, lp.queue - 100)             # the worker reads 100 photos between looks
    lp = Loop(service, monkeypatch, queue=450, step=step, looks=12, delays=False).go()
    assert lp.ran == [5 * S.SELFCHECK_QUEUE_LOOK], lp.ran          # the look after the last photo was read


def test_a_long_import_is_checked_every_ten_minutes_never_later_than_the_note_says(service, monkeypatch):
    t0 = checked(service)
    late_card(service, t0)

    def step(lp):
        lp.queue -= 1                                  # a slow box: the queue never empties in this test
        late_card(service, t0, n=1)                    # and more of the card keeps landing
    lp = Loop(service, monkeypatch, queue=100000, step=step, looks=100, delays=False, cap=20).go()
    assert lp.ran and lp.ran[0] <= selfcheck.QUEUE_WAIT_S + S.SELFCHECK_QUEUE_LOOK, lp.ran
    gaps = [b - a for a, b in zip(lp.ran, lp.ran[1:])]
    assert len(gaps) >= 2 and all(g >= selfcheck.QUEUE_WAIT_S for g in gaps), lp.ran      # not after every few photos
    assert all(g <= selfcheck.QUEUE_WAIT_S + 2 * S.SELFCHECK_QUEUE_LOOK for g in gaps), lp.ran


def test_a_stalled_queue_right_after_a_check_still_runs_within_the_wait(service, monkeypatch):
    t0 = checked(service)
    late_card(service, t0)

    def step(lp):
        if lp.n == 3:
            late_card(service, t0, n=5)                # another batch lands just after the check ran
    lp = Loop(service, monkeypatch, queue=34, step=step, looks=60, delays=False, cap=20).go()
    landed = 3 * 20
    assert len(lp.ran) == 2 and lp.ran[0] == 20 and lp.ran[1] - landed <= selfcheck.QUEUE_WAIT_S, lp.ran


def test_the_note_says_what_the_check_waits_for(service):
    """Never "about 1 min" when it waits for photos: the count, and the most it can take."""
    t0 = checked(service)
    with service.writer() as con:
        f = forecast.build(con, service.settings)
        assert not f["self_check"].get("pending") and "waiting_for_photos" not in f["self_check"]
    late_card(service, t0)
    with service.writer() as con:
        f = forecast.build(con, service.settings)
        assert f["self_check"]["pending"] and "waiting_for_photos" not in f["self_check"]
        assert f["self_check"]["eta_minutes"] == 1                      # nothing queued: it starts at once
        for queued, words in ((1, "once 1 photo still being read is in"), (34, "once 34 photos still being read are in"),
                              (5030, "once 5,030 photos still being read are in")):
            con.execute("DELETE FROM photos WHERE status = 'queued'")
            for i in range(queued):
                con.execute("INSERT INTO photos (path, size, status, camera, queued_at) VALUES (?, 1, 'queued', 'sd', ?)",
                            (f"sd/q{i}.jpg", t0.strftime(ISO)))
            f = forecast.build(con, service.settings)
            sc = f["self_check"]
            assert sc["pending"] and sc["waiting_for_photos"] == queued and sc["eta_minutes"] == 11
            assert forecast.checking_note(sc["eta_minutes"], queued) == (
                f"Checking the forecast against your photos {words} (within about 11 min). The percentages show "
                "once it’s done; better or worse than usual already works.")
        # after a setup change the check doesn't wait for them: the plain note
        service.settings.visit_gap_minutes += 5
        sc = forecast.build(con, service.settings)["self_check"]
        assert sc["pending"] and "waiting_for_photos" not in sc and sc["eta_minutes"] == 1
    assert forecast.checking_note(1, 0) == forecast.PCT_CHECKING.format(n=1)
    assert forecast.checking_note(3, -5) == forecast.PCT_CHECKING.format(n=3)       # junk: the plain note


def test_the_waiting_note_reaches_an_animal_without_a_percentage(demo, tmp_path):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = Settings(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False)
    m = selfcheck.load(con)
    m["setup"] = selfcheck.setup_mark(con, s)
    m["groups"]["deer_all"].update(show_pct=False, range=None)
    m["photo_count"] = max(0, m["photo_count"] - 50)        # 50 photos came in since, older than the newest one
    selfcheck.save(con, m)
    with con:
        cam = con.execute("SELECT min(camera) FROM cameras").fetchone()[0]
        for i in range(34):
            con.execute("INSERT INTO photos (path, size, status, camera, queued_at) VALUES (?, 1, 'queued', ?, ?)",
                        (f"{cam}/q{i}.jpg", cam, "2026-01-01T00:00:00"))
    a = forecast.build(con, s)["animals"]["deer_all"]
    assert a["pct_reason"] == "checking" and "once 34 photos still being read are in (within about" in a["pct_note"]
    assert "about 1 min" not in a["pct_note"]


def test_the_first_wait_after_a_restart_ends_for_a_setup_change(service, monkeypatch):
    """F21: the first 120 s after a restart were a plain wait."""
    checked(service)
    seen = []

    def step(lp):
        seen.append(lp.t - 1000.0)
        if lp.n == 1:
            service.request_selfcheck(urgent=True)     # a location saved 30 s after the restart
    lp = Loop(service, monkeypatch, queue=500, step=step, looks=3, first_wake=30).go()
    assert lp.ran == [30.0], lp.ran                     # at once, with 500 photos queued


def test_a_check_already_due_at_start_runs_within_seconds_not_after_two_minutes(service, monkeypatch):
    t0 = checked(service)
    late_card(service, t0)                              # the server was stopped before the check could run again
    lp = Loop(service, monkeypatch, queue=0, looks=3).go()
    assert lp.ran == [selfcheck.FIRST_DELAY_S], lp.ran
    checked_again = Loop(service, monkeypatch, queue=0, looks=2).go()
    assert checked_again.ran == [] and checked_again.waits[0] == S.SELFCHECK_DELAY     # nothing due: the usual wait


def test_a_rebuilt_forecast_wakes_the_check(service):
    service._selfcheck_wake.clear()
    service.request_forecast()
    service.work_once()
    assert service._selfcheck_wake.is_set()


# ------------------------------------------------------------------ F13: a late card after photos went away
def _mark(con):
    return {"version": selfcheck.MODEL_VERSION, "checked_at": "2026-11-25T00:00:00", "groups": {},
            **selfcheck.photo_mark(con)}


def test_late_photos_are_seen_after_some_counted_photos_went_away(service):
    """The reviewer's R4: 3 counted photos turn out to be duplicates, then 2 older photos come in."""
    t0 = datetime(2026, 11, 1, 6)
    with service.writer() as con:
        ids = [add_photo(con, "sd", t0 + timedelta(days=d)) for d in range(20)]
        m = _mark(con)
        assert not selfcheck.late_photos(con, m)
        con.execute("UPDATE photos SET status = 'duplicate' WHERE photo_id IN (?, ?, ?)", ids[:3])
        assert not selfcheck.late_photos(con, m)                       # photos going away alone isn't a late card
        add_photo(con, "sd", t0 + timedelta(days=5, hours=3))          # an older photo, in after the check
        add_photo(con, "sd", t0 + timedelta(days=6, hours=3))
        assert selfcheck.late_photos(con, m) and selfcheck.outdated(con, m)
        assert not selfcheck.late_photos(con, _mark(con))              # checked again: up to date


def test_late_photos_by_count_and_by_row_on_odd_marks(service):
    t0 = datetime(2026, 11, 1, 6)
    with service.writer() as con:
        ids = [add_photo(con, "sd", t0 + timedelta(days=d)) for d in range(20)]
        m = _mark(con)
        # newer photos only: not a late card (grown() looks at those)
        add_photo(con, "sd", t0 + timedelta(days=30))
        assert not selfcheck.late_photos(con, m)
        # a photo that keeps an older row: queued before the check, processed after it (the count sees it)
        con.execute("UPDATE photos SET status = 'queued' WHERE photo_id = ?", (ids[4],))
        m2 = _mark(con)
        con.execute("UPDATE photos SET status = 'done' WHERE photo_id = ?", (ids[4],))
        assert selfcheck.late_photos(con, m2)
        # a photo dated in the future (a camera clock never set) with a new row is never a late photo
        add_photo(con, "sd", datetime(2099, 1, 1))
        assert not selfcheck.late_photos(con, _mark(con))
        # junk marks from an old or hand-edited check: no crash, and no check that runs again and again
        base = _mark(con)
        for junk in ({"photo_max_id": None}, {"photo_max_id": "7"}, {"photo_max_id": -3}, {"photo_max_id": True},
                     {"photo_count": None}, {"photo_count": "20"}, {"photo_count": -1}, {"photo_count": 2.5},
                     {"photo_max_ts": None}, {"photo_max_ts": ""}, {"photo_count": None, "photo_max_id": None}):
            assert selfcheck.late_photos(con, {**base, **junk}) is False, junk
        assert selfcheck.late_photos(con, {}) is False


# ------------------------------------------------------------------ F14: weather turned off isn't a failed fetch
def _demo_copy(demo, tmp_path, **kw):  # noqa: F811
    shutil.copy(demo / "forecast.db", tmp_path / "forecast.db")
    con = db.connect(tmp_path / "forecast.db")
    s = Settings(**{**dict(data_dir=tmp_path, tz="America/Denver", lat=33.30, lon=-108.45, weather_enabled=False), **kw})
    return con, s


def test_weather_turned_off_isnt_called_a_failed_fetch(demo, tmp_path):  # noqa: F811
    """The reviewer's R6."""
    con, s = _demo_copy(demo, tmp_path)
    with con:
        con.execute("DELETE FROM weather_forecast")
    f = forecast.build(con, s)
    notes = [n for p in f["properties"] for n in p["notes"]]
    assert not any("fetch" in n for n in notes), notes
    assert forecast.NO_WEATHER_OFF in notes and "Settings → Location & time" in forecast.NO_WEATHER_OFF
    assert f["weather_off"] is True
    # said once at the top, however many properties there are
    assert f["notes"].count(forecast.NO_WEATHER_OFF) == 1, f["notes"]
    # weather on and nothing stored (the server is offline, or the fetch failed): that's what it says
    s.weather_enabled = True
    f = forecast.build(con, s)
    notes = [n for p in f["properties"] for n in p["notes"]]
    assert forecast.NO_WEATHER in notes and forecast.NO_WEATHER_OFF not in notes and f["weather_off"] is False
    # no location: that's the cause named, not the weather
    s2 = Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False)
    with con:
        con.execute("UPDATE properties SET lat = NULL, lon = NULL")
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")
    f = forecast.build(con, s2)
    notes = [n for p in f["properties"] for n in p["notes"]]
    assert f["location_missing"] and not any("weather forecast" in n.lower() for n in notes), notes


def test_the_web_app_words_weather_off_with_the_way_to_turn_it_on():
    js = (ROOT / "src/chforecast/webapp/app.js").read_text()
    assert 'F.weather_off ? (GUEST ? "The owner turned the weather forecast off' in js
    assert 'href="#settings/location">Turn it on</a>' in js


# ------------------------------------------------------------------ F16: 0, 0 is refused everywhere, like in Settings
def test_zero_zero_is_refused_for_a_property_and_a_camera(service):
    with service.writer() as con:
        add_photo(con, "sd", datetime(2026, 11, 1, 6))
    client = TestClient(create_app(service))
    for method, url in (("patch", "/api/v1/properties/1"), ("patch", "/api/v1/cameras/sd"), ("post", "/api/v1/properties")):
        for zero in ({"lat": 0, "lon": 0}, {"lat": 0.0, "lon": -0.0}):
            body = {**zero, **({"name": "Back forty"} if method == "post" else {})}
            r = getattr(client, method)(url, headers=ADMIN, json=body)
            assert r.status_code == 422 and "0, 0 is in the ocean" in r.text, (url, zero, r.status_code, r.text)
        for junk in ({"lat": 200, "lon": 0}, {"lat": "abc", "lon": 1}, {"lat": 5}, {"lat": True, "lon": False},
                     {"lat": None, "lon": 3}, {"lat": float("1e400") if False else 1e308, "lon": 0}):
            body = {**junk, **({"name": "Back forty"} if method == "post" else {})}
            assert getattr(client, method)(url, headers=ADMIN, json=body).status_code == 422, (url, junk)
    with service.writer() as con:
        assert con.execute("SELECT count(*) FROM properties").fetchone()[0] == 1
        assert con.execute("SELECT lat, lon FROM properties").fetchone()[:] == (None, None)
        assert con.execute("SELECT lat, lon FROM cameras").fetchone()[:] == (None, None)
    # on the equator or the prime meridian alone is a real place; a property's location can't be cleared (a camera's can)
    assert client.patch("/api/v1/properties/1", headers=ADMIN, json={"lat": 0, "lon": 33.3}).status_code == 200
    assert client.patch("/api/v1/cameras/sd", headers=ADMIN, json={"lat": 51.5, "lon": 0}).status_code == 200
    assert client.patch("/api/v1/properties/1", headers=ADMIN, json={"lat": None, "lon": None}).status_code == 422
    assert client.patch("/api/v1/cameras/sd", headers=ADMIN, json={"lat": None, "lon": None}).status_code == 200


# ------------------------------------------------------------------ F18: a part of the cameras while a check is pending
def test_a_part_of_the_cameras_isnt_promised_percentages_while_the_check_is_pending(demo, tmp_path):  # noqa: F811
    con, s = _demo_copy(demo, tmp_path, visit_gap_minutes=45)       # the setup changed: the check is pending
    assert selfcheck.due(con, s=s)
    one = con.execute("SELECT camera FROM cameras ORDER BY (SELECT count(*) FROM photos p WHERE p.camera = "
                      "cameras.camera) DESC LIMIT 1").fetchone()[0]
    whole = forecast.build(con, s)
    assert whole["self_check"]["pending"]
    part = forecast.build(con, s, cameras=[one])
    assert part["animals"], "the busiest demo camera has enough visits for a forecast"
    for a in part["animals"].values():
        # round 3 (R3-3): "Checking…" whatever the selection, still without promising a part its own %
        assert not a["show_pct"] and a["pct_reason"] == "checking"
        assert a["pct_note"] == forecast.PCT_CHECKING_PART.format(n=part["self_check"]["eta_minutes"]), a["pct_note"]
        assert "show once it’s done" not in a["pct_note"] and "pick All" not in a["pct_note"]
    # no stored check at all (a new server): the same for a part, "Checking…" for all of them
    with con:
        db.set_meta(con, selfcheck.MODEL_META, "")
    for a in forecast.build(con, s, cameras=[one])["animals"].values():
        assert a["pct_note"].startswith("Checking the forecast against your photos…") and a["pct_reason"] == "checking"
        assert "show once it’s done" not in a["pct_note"]
    for a in forecast.build(con, s)["animals"].values():
        assert a["pct_reason"] == "checking" and a["pct_note"].startswith("Checking the forecast")


# ------------------------------------------------------------------ F19: the no-location note is true as worded
def test_the_no_location_note_doesnt_say_percentages_cant_be_checked():
    assert "can't be checked" not in forecast.PCT_NO_LOCATION and "can’t be checked" not in forecast.PCT_NO_LOCATION
    assert forecast.PCT_NO_LOCATION.startswith("Set your cameras’ location in Settings → Location & time")
    assert "Until then there’s no percentage here" in forecast.PCT_NO_LOCATION


# ------------------------------------------------------------------ F20: the rut note, once, and only for the owner
def _two_properties(service):
    t0 = start(40)
    with service.writer() as con:
        season(con, "sd", t0, range(39))
        season(con, "north", t0, range(39))
        pid = con.execute("INSERT INTO properties (name, created_at) VALUES ('Back forty', '2026-01-01T00:00:00')").lastrowid
        con.execute("UPDATE cameras SET property_id = ? WHERE camera = 'north'", (pid,))
    return pid


def rut_notes(f):
    return [n for n in f["notes"] if "rut date" in n or "peak of the rut" in n]


def test_the_rut_note_is_said_once_and_names_properties_only_when_they_differ(service):
    pid = _two_properties(service)
    with service.writer() as con:
        f = forecast.build(con, service.settings)
        assert rut_notes(f) == ["No rut date, so the forecast leaves the rut out. Enter one in Settings → Cameras & "
                                "properties → Properties if you know it."]
        con.execute("UPDATE properties SET rut_peak = '11-10' WHERE property_id = 1")
        f = forecast.build(con, service.settings)
        assert rut_notes(f) == ["Back forty: no rut date, so the forecast leaves the rut out. Enter one in Settings → "
                                "Cameras & properties → Properties if you know it."]
        con.execute("UPDATE properties SET rut_peak = '11-12' WHERE property_id = ?", (pid,))
        assert rut_notes(forecast.build(con, service.settings)) == []
        # a date that isn't one (a hand edit, an old backup) is no date: the note is back, no crash
        for junk in ("02-30", "soon", "13-45", "  "):
            con.execute("UPDATE properties SET rut_peak = ?", (junk,))
            assert len(rut_notes(forecast.build(con, service.settings))) == 1, junk
    service.settings.rut_peak = "11-08"                   # the server-wide date covers every property
    with service.writer() as con:
        assert rut_notes(forecast.build(con, service.settings)) == []


def test_a_share_key_doesnt_get_the_owners_rut_note(service):
    from chforecast import access
    _two_properties(service)
    with service.writer() as con:
        key = access.create(con, "Guest", ["forecast"], "2026-01-01T00:00:00")[1]
    service.request_forecast()
    service.work_once()
    client = TestClient(create_app(service))
    mine = client.get("/api/v1/forecast", headers=ADMIN).json()
    theirs = client.get("/api/v1/forecast", headers={"Authorization": f"Bearer {key}"}).json()
    assert len(rut_notes(mine)) == 1 and rut_notes(theirs) == []
    assert [n for n in theirs["notes"] if "check your state's regulations" in n]       # the rest stays
    # a forecast stored by the version before (a note per property) is cleaned for a guest too
    old = {"notes": ["Forecast only.", "Main property: no peak of the rut set, so the forecast leaves the rut out. "
                                       "Enter it in Settings if you know it."]}
    assert forecast.for_guest(old)["notes"] == ["Forecast only."]
    new = {"notes": ["Forecast only.", "Main property: no rut date, so the forecast leaves the rut out. Enter one in "
                                       "Settings → Cameras & properties → Properties if you know it."]}
    assert forecast.for_guest(new)["notes"] == ["Forecast only."]
    for junk in ({}, {"notes": None}, {"notes": []}):
        forecast.for_guest(junk)


# ------------------------------------------------------------------ F9: the privacy wording matches what is sent
def test_with_no_location_saved_the_camera_spots_middle_is_the_weather_point_rounded(service):
    """What goes to the weather service when the owner never saved a location: the middle of the camera spots (a
    spot can come from a photo's GPS tag), rounded to 0.1 degree like any other. Made-up spots near the demo
    location."""
    from chforecast import places, weather
    with service.writer() as con:
        add_photo(con, "a", datetime(2026, 11, 1, 6))
        add_photo(con, "b", datetime(2026, 11, 1, 7))
        assert places.places(con, service.settings)[1].point is None        # no spots, no location: nothing to send
        con.execute("UPDATE cameras SET lat = 33.3123, lon = -108.4467 WHERE camera = 'a'")
        con.execute("UPDATE cameras SET lat = 33.2877, lon = -108.4533 WHERE camera = 'b'")
        pl = places.places(con, service.settings)[1]
        assert pl.source == "cameras" and pl.point == "33.3,-108.5"         # one decimal: about 10 km
        sent = []
        service.settings.weather_enabled = True
        orig = weather._get
        weather._get = lambda url, q: sent.append((url, q)) or {"time": []}
        try:
            weather.update_forecast(con, service.settings, pl.point)
            weather.update_recorded(con, service.settings, pl.point, datetime(2026, 11, 1).date(),
                                    datetime(2026, 11, 3).date())
        finally:
            weather._get = orig
        assert sent and all((q["latitude"], q["longitude"]) == (33.3, -108.5) for _, q in sent)
        for _, q in sent:                                                    # and nothing else about the server
            assert set(q) <= {"latitude", "longitude", "timezone", "hourly", "forecast_days", "past_days",
                              "start_date", "end_date", "temperature_unit", "wind_speed_unit", "precipitation_unit"}
        # weather off: nothing is sent, whatever the spots are
        service.settings.weather_enabled = False
        del sent[:]
        weather._get = lambda url, q: sent.append(q) or {"time": []}
        try:
            weather.update_forecast(con, service.settings, pl.point)
            weather.update_recorded(con, service.settings, pl.point, datetime(2026, 11, 1).date(),
                                    datetime(2026, 11, 3).date())
        finally:
            weather._get = orig
        assert sent == []


def test_the_privacy_wording_says_camera_spots_can_be_the_weather_location():
    for path, needles in {
        "README.md": ("the server uses the middle of your camera spots instead", "GPS tag", "Use the weather forecast"),
        "docs/data-sources.md": ("With neither saved, the middle of that property's camera spots", "GPS tag (EXIF)",
                                 "rounded to 0.1°", "a share key\n  never sees a location"),
        "docs/howto/see-what-the-server-contacts.md": ("the middle of your camera spots", "GPS tags"),
        "docs/howto/set-the-location-and-time-zone.md": ("Using your cameras' location", "GPS tags", "about 10 km"),
        "docs/setup-guide.md": ("filled in from your photos' GPS tags", "what goes to the weather service"),
        "docs/disclaimers.md": ("middle of your camera spots",),
        "src/chforecast/webapp/app.js": ("or their photos’ GPS tags. Rounded to about 10 km, it’s what goes to the "
                                         "weather service", "or with none saved the middle of your camera spots"),
    }.items():
        text = (ROOT / path).read_text()
        for n in needles:
            assert n in text, (path, n)


# ------------------------------------------------------------------ a broken stored range is no range
def test_a_broken_stored_range_is_no_range_never_a_crash_or_a_number(demo, tmp_path):  # noqa: F811
    """Junk in the stored check's range (a hand edit, an old backup): no range, with or without a location."""
    con, s = _demo_copy(demo, tmp_path)
    m = selfcheck.load(con)
    m["setup"] = selfcheck.setup_mark(con, s)
    m["groups"]["deer_all"].update(show_pct=False, recent={"weeks": 2, "said": 0.32, "seen": 0.06, "ok": False})
    good = m["groups"]["deer_all"]["range"]
    assert selfcheck.group_model(m, "deer_all")["range"] == good
    for junk in ({"ok": True, "half": "wide"}, {"ok": True}, {"half": 0.1}, [], "x", 3, {**good, "half": float("nan")},
                 {**good, "half": -0.2}, {**good, "half": 5}, {**good, "held": None}, {**good, "tested_weeks": "4"},
                 {**good, "half": True}, None):
        m3 = dict(m, groups={**m["groups"], "deer_all": {**m["groups"]["deer_all"], "range": junk}})
        selfcheck.save(con, m3)
        a = forecast.build(con, s)["animals"]["deer_all"]
        assert not a["show_range"] and a["range"] is None, junk
        assert all(w["pct_low"] is None and w["pct_high"] is None for w in a["windows"]), junk
        assert a["pct_reason"] == "not_reliable" and "Too few checked weeks for a range yet" in a["pct_note"], junk


# ------------------------------------------------------------------ no range numbers next to "set the location"
def test_no_range_numbers_while_a_property_has_no_location(demo, tmp_path):  # noqa: F811
    con, s = _demo_copy(demo, tmp_path)
    m = selfcheck.load(con)
    m["setup"] = selfcheck.setup_mark(con, s)
    assert m["groups"]["deer_all"]["range"]["ok"]
    m["groups"]["deer_all"].update(show_pct=False, recent={"weeks": 2, "said": 0.32, "seen": 0.06, "ok": False})
    selfcheck.save(con, m)
    a = forecast.build(con, s)["animals"]["deer_all"]
    assert a["show_range"] and a["range"] and all(w["pct_low"] is not None for w in a["windows"])    # with a location
    # the location is cleared (or was never saved: defaults, no property location, no camera spots)
    with con:
        con.execute("UPDATE properties SET lat = NULL, lon = NULL")
        con.execute("UPDATE cameras SET lat = NULL, lon = NULL")
    s2 = Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False)
    for model in (m, {**m, "setup": selfcheck.setup_mark(con, s2)}):         # before and after the recheck
        selfcheck.save(con, model)
        f = forecast.build(con, s2)
        assert f["location_missing"]
        a = f["animals"]["deer_all"]
        assert a["pct_reason"] == "no_location" and a["pct_note"] == forecast.PCT_NO_LOCATION
        assert a["show_range"] is False and a["range"] is None
        for blk in [a] + [p["animals"]["deer_all"] for p in f["properties"]]:
            for w in blk["windows"]:
                assert w["pct_low"] is None and w["pct_high"] is None and w["pct"] is None and w["p"] is None
                assert w["headline"] in ("record", "reason")


# ------------------------------------------------------------------ round 2, R2-3: what's said for a gone camera
def _notes(service):
    with service.writer() as con:
        ps = M.gather(con, service.settings, _cams(service))
        return ps, forecast.build(con, service.settings)["notes"]


def test_a_gone_camera_is_never_said_to_count_after_the_next_card_pull(service):
    """A camera logged as taken down has no card pull coming: nothing is held back, no note says one is, and the
    note says what's true instead. (Round 3: only the owner's log makes a camera "gone", never a newer camera.)"""
    t0 = start(110)
    with service.writer() as con:
        season(con, "old", t0, range(40))
        season(con, "new", t0, range(40, 108))
    ps, notes = _notes(service)
    last = t0 + timedelta(days=39, hours=18)
    assert ps[0].until == last and ps[0].gone == []                     # waited for until the owner says so
    assert [n for n in notes if "next card pull" in n]
    with service.writer() as con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'old', 'removed')",
                    (last.strftime(ISO),))
    ps, notes = _notes(service)
    assert ps[0].until is None and [w for _, w in ps[0].gone] == ["taken_down"]
    assert notes.count(f"Main property: One camera’s photos stop on {last:%b} {last.day}, and it was logged as taken "
                       "down: no card pull is waited for, and the forecast learns from the cameras running "
                       "since.") == 1, notes
    assert not [n for n in notes if "card not pulled" in n or "next card pull" in n or "catches up" in n], notes


def test_a_camera_logged_as_taken_down_says_so_and_a_waiting_one_keeps_its_own_note(service):
    last = _sd_and_cell(service)
    ps, notes = _notes(service)
    assert ps[0].until == last and ps[0].gone == [] and M.gone_note(ps[0]) is None
    assert [n for n in notes if "one camera’s photos stop" in n.lower()]            # the waiting camera's own note
    assert not [n for n in notes if "taken down" in n]
    with service.writer() as con:
        con.execute("INSERT INTO refills (property_id, ts, camera, kind) VALUES (1, ?, 'sd', 'removed')",
                    (last.strftime(ISO),))
    ps, notes = _notes(service)
    assert ps[0].until is None and ps[0].gone == [(last, "taken_down")]
    assert [n for n in notes if "it was logged as taken down: no card pull is waited for" in n], notes
    assert not [n for n in notes if "you logged" in n]                             # the same words suit a share key
    assert not [n for n in notes if "card not pulled" in n or "next card pull" in n or "catches up" in n], notes
    assert "sd" not in " ".join(notes)                                             # no camera named


def test_gone_note_on_old_and_odd_cases(service):
    # a camera silent for longer than a season was never waited for: nothing to say
    t0 = start(200)
    with service.writer() as con:
        season(con, "old", t0, range(40))
        season(con, "new", t0, range(60, 199))
    ps, notes = _notes(service)
    assert ps[0].until is None and ps[0].gone == [] and not [n for n in notes if "photos stop" in n]
    # several, for different reasons, and nothing at all
    p = types.SimpleNamespace(gone=[(datetime(2026, 11, 3), "taken_down"), (datetime(2026, 11, 9), "taken_down")])
    assert M.gone_note(p) == ("2 cameras’ photos stop, the first on Nov 3, and they were logged as taken down: no "
                              "card pull is waited for, and the forecast learns from the cameras running since.")
    p.gone = [(datetime(2026, 11, 3), "taken_down"), (datetime(2026, 11, 9), "taken_down")]
    assert "they were logged as taken down" in M.gone_note(p)
    assert M.gone_note(types.SimpleNamespace(gone=[])) is None


# ------------------------------------------------------------------ release gate: one change, one request
def test_the_location_card_binds_its_handlers_once_however_often_it_is_drawn():
    """The card keeps its form when it is drawn again (after Sharing & access or Advanced is saved): handlers that
    were added each time sent every later change once per draw (3 identical PUTs after two such saves). They are
    set, not added."""
    js = (ROOT / "src/chforecast/webapp/app.js").read_text()
    a = js.index("function bindLocForm(")
    body = js[a:js.index("async function loadAdminSettings()", a)]
    assert "addEventListener" not in body
    for h in ("f.onsubmit =", "f.oninput =", "f.onchange =", "f.onfocusout ="):
        assert body.count(h) == 1, h


# ------------------------------------------------------------------ release gate: plain words for a number out of range
def test_a_number_out_of_range_is_said_in_plain_words(service):
    with service.writer() as con:
        add_photo(con, "sd", datetime(2026, 11, 1, 6))
    client = TestClient(create_app(service))
    for body, says in (({"lat": 91, "lon": 0}, "lat: a latitude is between -90 and 90"),
                       ({"lat": 10, "lon": -181}, "lon: a longitude is between -180 and 180")):
        r = client.patch("/api/v1/properties/1", headers=ADMIN, json=body)
        assert r.status_code == 422 and r.json()["detail"] == says, r.text
    for url, body in (("/api/v1/cameras/sd", {"lat": -200, "lon": 500}), ("/api/v1/cameras/sd", {"lat": 1e308, "lon": 1})):
        r = client.patch(url, headers=ADMIN, json=body)
        assert r.status_code == 422, r.text
        d = r.json()["detail"]
        assert d == "Latitude goes from -90 to 90 and longitude from -180 to 180. Check the numbers.", d   # once
    r = client.put("/web/api/admin/settings", headers=ADMIN, json={"lat": 95, "lon": 3})
    assert r.status_code == 422 and "Input should" not in r.text and "-90 to 90" in r.text, r.text
    for url, body, words in (("/api/v1/cameras/sd", {"offset_hours": 99}, "offset_hours: should be 24 or less"),
                             ("/api/v1/cameras/sd", {"offset_hours": -99}, "offset_hours: should be -24 or more"),
                             ("/api/v1/cameras/sd", {"fov": 0}, "fov: should be 1 or more"),
                             ("/api/v1/cameras/sd", {"facing": 400}, "facing: should be 360 or less")):
        r = client.patch(url, headers=ADMIN, json=body)
        assert r.status_code == 422 and r.json()["detail"] == words, r.text
    assert "Input should" not in client.get("/api/v1/forecast?days=99", headers=ADMIN).text


def test_plain_errors_on_odd_error_lists():
    from chforecast.admin_web import plain_errors
    assert plain_errors([{"type": "less_than_equal", "loc": ("body", "n"), "msg": "Input should be x"}]) == "n: is out of range"
    assert plain_errors([{"type": "greater_than", "loc": ("body", "n"), "ctx": {"gt": 0.0}}]) == "n: should be more than 0"
    assert plain_errors([{"type": "less_than", "loc": ("query", "n"), "ctx": {"lt": 2.5}}]) == "n: should be less than 2.5"
    assert plain_errors([{"type": "finite_number", "loc": ("body", "lat")}]) == "lat: should be an ordinary number"
    assert plain_errors([{"type": "less_than_equal", "loc": ("body",), "ctx": {}}]) == "body: is out of range"
    assert plain_errors([]) == "" and plain_errors([{}]) == "body: invalid"


# ------------------------------------------------------------------ release gate: words and their button never touch
def test_a_banner_or_note_button_keeps_a_gap_from_the_words_when_it_wraps():
    css = (ROOT / "src/chforecast/webapp/app.css").read_text()
    assert ".banner .bannerbtn{margin:8px 0 2px 8px;padding:3px 10px;font-size:13px" in css      # the size as before
    assert ".note .bannerbtn{margin:8px 0 2px 8px}" in css


# ------------------------------------------------------------------ safety: a common home network is never an example
def test_no_script_or_fixture_names_the_192_168_1_network():
    """Scripts and tests must never be able to send anything to a real home network (the most common home range is
    the one named below). An address a script opens is 192.0.2.x (TEST-NET-1, never routed) or a .example or
    .invalid name; a value that only has to look private (a header, a list on a page, a classifier's input) is another private range."""
    bad = "192.168." + "1."
    skip = {".webp", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pt", ".onnx", ".zip", ".gz", ".db"}
    hits = []
    for top in ("tests", "tools"):
        for p in sorted((ROOT / top).rglob("*")):
            if p.is_file() and p.suffix.lower() not in skip and "__pycache__" not in p.parts and "node_modules" not in p.parts:
                try:
                    text = p.read_text()
                except (UnicodeDecodeError, OSError):
                    continue
                hits += [f"{p.relative_to(ROOT)}:{i}" for i, line in enumerate(text.splitlines(), 1) if bad in line]
    assert not hits, hits
