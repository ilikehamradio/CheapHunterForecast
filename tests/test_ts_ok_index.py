"""TS_OK beside a time window: SQLite reads that window of the camera's photos, not the camera's whole history (a fix to
a visit of 1,178 photos took 3.7 s: hundreds of these reads)."""
from chforecast import db


def test_a_time_window_with_ts_ok_reads_only_the_window(tmp_path):
    con = db.init(tmp_path / "forecast.db")
    q = ("SELECT photo_id FROM photos WHERE status = 'done' AND " + db.TS_OK + " AND camera IS ? AND ts BETWEEN ? AND ?")
    con.execute("PRAGMA foreign_keys = OFF")
    steps = [0]
    with con:
        con.executemany("INSERT INTO photos (source_id, path, camera, size, status, ts, queued_at) VALUES (1, ?, 'cam', 1, 'done', ?, '2026-01-01T00:00:00')",
                        [(f"cam/{i}.jpg", f"2026-{1 + i // 2800:02d}-{1 + i // 100 % 28:02d}T{i % 24:02d}:{i % 60:02d}:{i % 59:02d}")
                         for i in range(20000)])
    con.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1) and None, 100)
    n = len(con.execute(q, ("cam", "2026-03-10T00:00:00", "2026-03-10T23:59:59")).fetchall())
    con.set_progress_handler(None, 0)
    assert n == 100
    assert steps[0] < 200                    # the whole history: over 1,700 (in hundreds of SQLite's own steps)
