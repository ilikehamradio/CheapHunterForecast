"""Security review, third round (made-up data only): bringing in results lets every other save through and is taken
back whole after a crash; one rule for photo times in SQL and Python; photos with a date no camera has are said once;
a label named like a built-in group keeps out of the forecast's All deer; what a killed merge left is cleaned up."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import db, forecast, merge, models, pipeline, recount
from chforecast.api import create_app
from tests.conftest import FakeSource
from tests.test_merge import A, PW, T0, bring_in, counts, photos_of, processed_backup, server, stage
from tests.test_merge import quick_kdf  # noqa: F401  (a fixture)
from tests.test_sec_review2 import WEB, needs_node, nth, whole


def killed_merge(sv, staged, unseen=False, at=5, monkeypatch=None):
    """A merge in a process of its own that dies (no cleanup at all) once `at` photos are written."""
    pid = os.fork()
    if pid == 0:
        try:
            merge.BATCH = 2
            merge.apply(sv.settings, staged, unseen, progress=lambda done, total: os._exit(9) if done >= at else None)
        finally:
            os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 9


# --------------------------------------------------------------------------- R1: short turns, taken back whole
@pytest.mark.parametrize("unseen", [False, True])
def test_a_killed_merge_is_taken_back_at_the_servers_next_look(tmp_path, unseen):
    def extra(con):
        con.execute("INSERT INTO properties (name, note, created_at) VALUES ('North 40', '', '2026-01-01T00:00:00')")
        con.execute("UPDATE cameras SET property_id = 2, lat = 33.3, lon = -108.45 WHERE camera = 'ridge'")
    _, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"), extra=extra)
    sv = server(tmp_path, "mine", FakeSource() if unseen else photos_of(cam_folder="ridge"))
    sv.poll_once()
    before = whole(sv.settings.db_path)
    killed_merge(sv, stage(sv.settings, f, PW), unseen)
    con = db.connect(sv.settings.db_path)
    assert merge.unfinished(con) and counts(con)["done"] >= 5
    assert merge.recover(sv.settings, con) and not merge.recover(sv.settings, con)
    assert whole(sv.settings.db_path) == before
    con.close()
    assert merge.apply(sv.settings, stage(sv.settings, f, PW), unseen)["merged"] == 12


def test_the_worker_takes_a_killed_merge_back_before_anything_else(tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    killed_merge(sv, stage(sv.settings, f, PW), at=2)
    sv.work_once()
    con = sv.reader()
    assert not merge.unfinished(con) and counts(con) == {"done": 6}         # read by this server itself
    assert con.execute("SELECT count(*), count(DISTINCT photo_id) FROM detections").fetchone()[0] == 6


def test_taking_back_can_itself_be_cut_short(tmp_path, monkeypatch):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    before = whole(sv.settings.db_path)
    staged = stage(sv.settings, f, PW)
    with monkeypatch.context() as m:
        m.setattr(merge, "_merge_photo", nth(merge._merge_photo, 5))
        m.setattr(merge, "BATCH", 1)
        m.setattr(merge, "_undo_step", nth(merge._undo_step, 3, sqlite3.OperationalError))
        with pytest.raises(merge.NotTakenBack) as e:
            merge.apply(sv.settings, staged)
    assert "exactly as it was" not in str(e.value) and "by itself" in str(e.value)       # no false promise
    con = db.connect(sv.settings.db_path)
    assert merge.unfinished(con) and merge.recover(sv.settings, con)
    assert whole(sv.settings.db_path) == before


def test_a_running_merge_is_never_taken_back_or_joined_by_another(tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    staged, other, seen = stage(sv.settings, f, PW), db.connect(sv.settings.db_path), []

    def progress(done, total):
        seen.append(merge.recover(sv.settings, other))
        with pytest.raises(merge.MergeError, match="already"):
            merge.apply(sv.settings, staged)
    assert merge.apply(sv.settings, staged, progress=progress)["merged"] == 6
    assert seen and not any(seen)


def test_what_others_saved_during_a_merge_stays_when_it_is_taken_back(tmp_path):
    """A visit logged, a camera renamed and located, a photo the worker read: all theirs, whatever the merge does."""
    _, f = processed_backup(tmp_path, photos_of(), extra=lambda con: con.execute("UPDATE cameras SET lat = 33.3, lon = -108.4"))
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    con = db.connect(sv.settings.db_path)

    def progress(done, total):
        if not done:
            return
        with con:
            con.execute("INSERT INTO refills (ts, note) VALUES ('2026-10-04T10:00:00', 'card')")
            con.execute("UPDATE cameras SET name = 'Mine', lat = 40.0")
            pid = con.execute("SELECT max(photo_id) FROM photos WHERE status = 'done'").fetchone()[0]
            pipeline.remove_photo(con, pid, sv.settings)
            con.execute("UPDATE photos SET processed_at = '2026-12-01T00:00:00' WHERE photo_id = ?", (pid,))
        raise RuntimeError("stop")
    with pytest.raises(RuntimeError):
        merge.apply(sv.settings, stage(sv.settings, f, PW), progress=progress)
    assert con.execute("SELECT note FROM refills").fetchall()[0][0] == "card"
    assert tuple(con.execute("SELECT name, lat, lon FROM cameras").fetchone()) == ("Mine", 40.0, None)
    assert counts(con) == {"done": 1, "queued": 5} and not merge.unfinished(con)


def test_a_photo_queued_again_gets_its_old_boxes_and_the_owners_label_back(tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    sv.work_once()
    con = sv.reader()
    with con:
        d = con.execute("SELECT det_id, photo_id FROM detections ORDER BY det_id DESC LIMIT 1").fetchone()
        con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at) VALUES (?, ?, 'buck', x'00', '')", tuple(d))
        con.execute("INSERT OR REPLACE INTO embeddings VALUES (?, x'0102')", (d[0],))
        for (pid,) in con.execute("SELECT photo_id FROM photos").fetchall():
            pipeline.requeue(con, pid)
    before = whole(sv.settings.db_path)

    def stop(done, total):
        if done == total:
            raise RuntimeError("stop")
    with pytest.raises(RuntimeError):
        merge.apply(sv.settings, stage(sv.settings, f, PW), progress=stop)
    assert whole(sv.settings.db_path) == before
    assert bring_in(sv.settings, stage(sv.settings, f, PW))["merged"] == 6
    assert con.execute("SELECT count(*) FROM sightings").fetchone()[0] == 6


def test_a_copy_of_a_photo_that_is_taken_back_is_looked_at_again(tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    con = db.connect(sv.settings.db_path)
    with con:
        con.execute("INSERT INTO photos (path, size, status, camera, queued_at) VALUES ('zz/copy.JPG', 1, 'queued', "
                    "(SELECT camera FROM cameras LIMIT 1), '')")

    def stop(done, total):
        if done:
            with con:
                con.execute("UPDATE photos SET status = 'duplicate', processed_at = ? WHERE path = 'zz/copy.JPG'",
                            (db.now_local(sv.settings.zone),))
            raise RuntimeError("stop")
    with pytest.raises(RuntimeError):
        merge.apply(sv.settings, stage(sv.settings, f, PW), progress=stop)
    assert con.execute("SELECT status FROM photos WHERE path = 'zz/copy.JPG'").fetchone()[0] == "queued"


@pytest.mark.parametrize("same_process", [True, False])
def test_other_saves_wait_less_than_a_second_during_a_merge(tmp_path, monkeypatch, same_process):
    _, f = processed_backup(tmp_path, photos_of(n=60, cam_folder="ridge"))
    sv = server(tmp_path, "mine", photos_of(n=60, cam_folder="ridge"))
    sv.poll_once()
    staged, real, waits, over = stage(sv.settings, f, PW), merge._merge_photo, [], threading.Event()
    monkeypatch.setattr(merge, "_merge_photo", lambda *a: (time.sleep(0.02), real(*a))[1])

    def save():
        con = db.connect(sv.settings.db_path) if same_process else sqlite3.connect(sv.settings.db_path, timeout=30)
        while not over.is_set():
            t = time.monotonic()
            with con:
                con.execute("INSERT INTO refills (ts) VALUES ('2026-10-04T10:00:00')")
            waits.append(time.monotonic() - t)
            time.sleep(0.03)
        con.close()
    th = threading.Thread(target=save)
    th.start()
    try:
        assert merge.apply(sv.settings, staged)["merged"] == 120
    finally:
        over.set()
        th.join()
    assert len(waits) > 5 and max(waits) < 1
    assert sv.reader().execute("SELECT count(*) FROM refills").fetchone()[0] == len(waits)


# --------------------------------------------------------------------------- N2: what a killed merge left
def test_a_killed_merges_folder_goes_at_the_next_start_but_not_one_in_use(tmp_path):
    sv = server(tmp_path, "mine", photos_of())
    d = sv.settings.data_dir
    (d / ".merge-dead1").mkdir()
    (d / ".merge-dead1" / "incoming.db").write_bytes(b"x")
    (d / ".merge-upload-dead").write_bytes(b"x")
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "keep").write_text("x")
    (d / ".merge-link").symlink_to(tmp_path / "elsewhere")
    with merge.workdir(sv.settings) as tmp:
        create_app(sv)
        assert os.path.isdir(tmp)
    assert [p.name for p in d.glob(".merge-*")] == [".merge-link"] and (tmp_path / "elsewhere" / "keep").exists()


# --------------------------------------------------------------------------- R2: a label named like a group
@pytest.mark.parametrize("label", ["deer_all", "any", "doe_all"])
def test_a_label_named_like_a_group_keeps_out_of_the_forecasts_groups(label):
    g = forecast.group_defs({"buck", "doe", label})
    assert g["deer_all"] == ("Any deer", models.DEER) and g[models.group_key(label)][1] == (label,)
    assert g["any"][0] == "Any animal" and set(g["any"][1]) == {"buck", "doe", label}


# --------------------------------------------------------------------------- R4: one rule, and a recount never raises
ODD = ["", " ", "now", "2026-10-03", "2026-10-03 06:00:00", "2026-10-03T06:00", "2026-10-3T6:00:00", "2026-10-03T06:00:00Z",
       "2026-10-03T06:00:00.5", "2026-02-30T06:00:00", "2026-13-01T06:00:00", "2026-10-03T24:00:00", "2026-10-03T06:60:00",
       "2026-10-03T06:00:60", "2026-10-03T06:00:0x", "2026-10-03T06:00:00\n", " 2026-10-03T06:00:00", "2026-10-03T06:00:00\0",
       "２０26-10-03T06:00:00", "2461317.5", "1969-12-28", "2200-01-04", "2199-zz", "1999", "-2026-10-03T06:00:00",
       "1-01-05T00:00:00", "9999-12-27T23:59:59", "1969-12-27T23:59:59", "2200-01-05T00:00:00"]
FINE = ["2026-10-03T06:00:00", "2028-02-29T23:59:59", "1969-12-28T00:00:00", "2200-01-04T23:59:59"]


def test_the_time_rule_is_the_same_in_sql_and_in_python():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE t (ts TEXT)")
    for v in [*ODD, *FINE, None, 5, 2026.5, b"2026-10-03T06:00:00", b"\xff"]:
        con.execute("DELETE FROM t")
        con.execute("INSERT INTO t VALUES (?)", (v,))
        sql = bool(con.execute(f"SELECT count(*) FROM t WHERE {db.TS_OK}").fetchone()[0])
        assert sql == db.usable_ts(con.execute("SELECT ts FROM t").fetchone()[0]) == (v in FINE), repr(v)


@pytest.mark.parametrize("odd", ODD)
def test_a_recount_and_the_forecast_never_fail_on_an_odd_time(tmp_path, odd):
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    sv.work_once()
    con = sv.reader()
    with con:                                             # one photo and its sightings; another's sightings only
        con.execute("UPDATE photos SET ts = ?, cam_time = ? WHERE photo_id = 2", (odd, odd))
        con.execute("UPDATE sightings SET ts = ? WHERE photo_id IN (2, 3)", (odd,))
        con.execute("UPDATE detections SET label_prob = 0 WHERE photo_id = 4")
        con.execute("UPDATE detections SET label_prob = NULL, label_source = NULL WHERE photo_id = 5")
    recount.recount(con, sv.settings)
    recount.recount(con, sv.settings, around=[("main", odd), (None, odd), ("main", T0.isoformat())])
    with con:
        recount.recount_labels(con, sv.settings, [1, 2, 3])
        pipeline.regroup_all(con, sv.settings)
        pipeline.relight(con, sv.settings)
        pipeline.retime_camera(con, con.execute("SELECT camera FROM photos").fetchone()[0], sv.settings)
    forecast.build(con, sv.settings)
    assert TestClient(create_app(sv)).get("/web/api/season", headers=A).status_code == 200


# --------------------------------------------------------------------------- R3: said once
def test_photos_with_a_date_no_camera_has_are_said_once_with_where_to_look(tmp_path):
    sv = server(tmp_path, "mine", photos_of(cam_folder="ridge"))
    sv.poll_once()
    sv.work_once()
    c = TestClient(create_app(sv))
    status = lambda: c.get("/api/v1/status", headers=A).json()["odd_times"]
    assert status() is None
    con = sv.reader()

    def age(ids):
        with con:
            con.execute(f"UPDATE photos SET ts = '2200-06-01T00:00:00' WHERE photo_id IN ({ids})")
            db.set_meta(con, "counts_changed_at", f"2026-12-26T00:00:0{ids.count(',')}")
    age("1")
    path = con.execute("SELECT path FROM photos WHERE photo_id = 1").fetchone()[0]
    odd = status()
    assert odd["photos"] == 1 and odd["example"] == path
    assert odd["note"].startswith("1 photo from ") and "before 1970, or 2200 and later" in odd["note"] and path in odd["note"]
    url = "/api/v1/status/odd-times/seen"
    assert c.post(url).status_code == 401 and status() is not None
    assert c.post(url, headers=A).json() == {"odd_times": None} and status() is None          # once
    age("1,2")
    assert status()["note"].startswith("2 photos from ")                                      # more of them: again


# --------------------------------------------------------------------------- captions
@needs_node
def test_a_photos_caption_is_escaped_once():
    app = (WEB / "app.js").read_text()
    esc, text = (re.search(rf"^const {n} = .*$", app, re.M).group(0) for n in ("esc", "textOf"))
    names = ["North Tom & Jerry's Joe's", "a < b", "&amp;", "&#39;", '"x"', "plain"]
    js = f"{esc}\n{text}\nconsole.log(JSON.stringify({json.dumps(names)}.map(n => textOf('<b>' + esc(n) + '</b>').trim())))"
    out = subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == names
