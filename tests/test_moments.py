"""Exact moments (photos.ts_utc): kept beside the local time, so gaps are right on the night the clocks go back."""
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from chforecast import astro, db, fcmodel as M, moments, web
from tests.oldschema import drop_columns

CT = ZoneInfo("America/Chicago")
NIGHT = datetime(2026, 11, 1)
ISO = moments.ISO


def make(tmp_path, clock="local", stamps=(), names=None):
    con = db.init(tmp_path / "forecast.db")
    with con:
        con.execute("INSERT INTO cameras (camera, property_id, name, clock, created_at) VALUES ('a', 1, 'A', ?, '')", (clock,))
        for i, t in enumerate(stamps):
            local = astro.corrected_time(t, clock, 0, CT)
            con.execute("INSERT INTO photos (path, size, status, camera, cam_time, ts, queued_at) VALUES (?, 1, 'done', 'a', ?, ?, '')",
                        ((names or [f"a/{k:04}.jpg" for k in range(len(stamps))])[i], t.strftime(ISO), local.strftime(ISO)))
    return con


def got(con):
    return [r[0][11:16] for r in con.execute("SELECT ts_utc FROM photos ORDER BY photo_id")]


def test_a_camera_that_changes_its_clock_shows_it_by_its_files(tmp_path):
    t = [NIGHT.replace(hour=h, minute=m) for h, m in ((0, 50), (1, 20), (1, 55), (1, 2), (1, 40), (2, 5))]
    con = make(tmp_path, stamps=t)
    assert moments.fill(con, CT) == 6 and got(con) == ["05:50", "06:20", "06:55", "07:02", "07:40", "08:05"]
    assert moments.fill(con, CT) == 0


def test_files_in_no_order_say_nothing(tmp_path):
    t = [NIGHT.replace(hour=1, minute=m) for m in (40, 10, 50, 20)]
    con = make(tmp_path, stamps=t)
    moments.fill(con, CT)
    assert got(con) == ["06:40", "06:10", "06:50", "06:20"]


def test_a_camera_that_never_changes_its_clock_is_exact(tmp_path):
    # daylight time all year: it reads 1:30 and 2:30 for the two times the clock shows 1:30
    con = make(tmp_path, "always_dst", [NIGHT.replace(hour=1, minute=30), NIGHT.replace(hour=2, minute=30)])
    moments.fill(con, CT)
    assert got(con) == ["06:30", "07:30"] and {r[0][11:16] for r in con.execute("SELECT ts FROM photos")} == {"01:30"}


def test_a_corrected_time_and_another_zone_are_worked_out_again(tmp_path):
    con = make(tmp_path, stamps=[datetime(2026, 12, 1, 8), datetime(2026, 12, 1, 9)])
    moments.fill(con, CT)
    with con:
        con.execute("UPDATE photos SET ts = '2026-12-01T10:00:00' WHERE photo_id = 1")
        con.execute("UPDATE photos SET ts = ts, persons = 1 WHERE photo_id = 2")
    assert con.execute("SELECT ts_utc FROM photos ORDER BY photo_id").fetchall()[0][0] is None
    assert moments.fill(con, CT) == 1 and got(con) == ["16:00", "15:00"]
    assert moments.fill(con, ZoneInfo("America/Denver")) == 2 and got(con) == ["17:00", "16:00"]


def test_a_database_from_before_gets_the_column_and_keeps_its_photos(tmp_path):
    con = make(tmp_path, stamps=[datetime(2026, 7, 1, 8)])
    con.execute("DROP TRIGGER photos_moment")
    drop_columns(con, "photos", "ts_utc")
    con.commit()
    con.close()
    con = db.init(tmp_path / "forecast.db")
    assert moments.fill(con, CT) == 1 and got(con) == ["13:00"]
    con.close()
    raw = sqlite3.connect(tmp_path / "forecast.db")            # as an older version writes: it doesn't know the column
    raw.execute("INSERT INTO photos (path, size, status, camera, ts, queued_at) VALUES ('b', 1, 'done', 'a', '2026-07-01T09:00:00', '')")
    raw.commit()


def test_one_visit_across_the_clock_going_back_is_one(tmp_path):
    local = [NIGHT.replace(hour=1, minute=55), NIGHT.replace(hour=1, minute=2)]
    seen, exact = [(t, "a", "doe") for t in local], [moments.utc(local[0], CT), moments.utc(local[1], CT, 1)]
    gap = timedelta(minutes=10)
    assert len(M.visit_runs(seen, {"doe"}, gap)) == 2 and M.visit_runs(seen, {"doe"}, gap, None, exact) == [(local[0], local[1], ["a"])]
    rows = [{"photo_id": i, "ts": t.strftime(ISO), "ts_utc": u.strftime(ISO), "camera": "a", "label": "doe", "count": 1, "confidence": 0.9, "score": 0.9,
             "id_source": "model", "temp_f": None} for i, (t, u) in enumerate(zip(local, exact))]
    assert len(web.group_log(web.in_order(rows, CT), ("doe",), gap)) == 1


def test_a_silence_is_counted_in_real_hours():
    a = datetime(2026, 10, 30, 12)
    assert len(M.active_hours([a, a + timedelta(hours=72)], CT)) == 2 and len(M.active_hours([a, a + timedelta(hours=72)])) == 73      # 73 real hours
    assert len(M.active_hours([a, a + timedelta(hours=71)], CT)) == 72


def _row(i, t, at=None):
    return {"photo_id": i, "ts": t.strftime(ISO), "ts_utc": at and at.strftime(ISO), "camera": "a", "label": "doe", "count": 1, "confidence": 0.9, "score": 0.9,
            "id_source": "model", "temp_f": None}


def test_new_photos_without_a_moment_yet_are_compared_like_with_like():
    day = datetime(2026, 12, 1)
    t = [day.replace(hour=h, minute=m) for h, m in ((6, 0), (8, 0), (12, 0), (13, 30))]
    rows = [_row(i, x, moments.utc(x, CT) if i < 2 else None) for i, x in enumerate(t)]
    log = web.group_log(web.in_order(rows, CT), ("doe",), timedelta(minutes=10))
    assert [v[0] for v in log] == [x.strftime(ISO) for x in t] and all(v[0] == v[1] for v in log)


def test_a_time_corrected_while_the_moments_are_filled_is_not_overwritten(tmp_path):
    con = make(tmp_path, stamps=[datetime(2026, 12, 1, 8)])
    other = sqlite3.connect(tmp_path / "forecast.db", timeout=5)

    class Late:                      # another connection corrects the time between the reading and the writing
        def __getattr__(self, k):
            return getattr(con, k)

        def __enter__(self):
            return con.__enter__()

        def __exit__(self, *a):
            return con.__exit__(*a)

        def execute(self, q, *a):
            if q.startswith("SELECT camera, clock"):
                other.execute("UPDATE photos SET ts = '2026-12-01T10:00:00'")
                other.commit()
            return con.execute(q, *a)
    moments.fill(Late(), CT)
    assert con.execute("SELECT ts_utc FROM photos").fetchone()[0] is None
    moments.fill(con, CT)
    assert got(con) == ["16:00"]


def test_another_clock_setting_moves_the_moment_even_when_the_local_time_stays(tmp_path):
    from chforecast import pipeline
    from chforecast.config import Settings
    con = make(tmp_path, stamps=[NIGHT.replace(hour=1, minute=30)])
    moments.fill(con, CT)
    assert got(con) == ["06:30"]
    con.row_factory = sqlite3.Row
    with con:
        con.execute("UPDATE cameras SET clock = 'always_std'")
        rows = con.execute("SELECT photo_id, cam_time, ts FROM photos").fetchall()
        pipeline._retime_batch(con, "a", con.execute("SELECT * FROM cameras WHERE camera = 'a'").fetchone(), rows, Settings(data_dir=tmp_path, tz="America/Chicago"), {"changed": 0})
    moments.fill(con, CT)
    assert got(con) == ["07:30"]
