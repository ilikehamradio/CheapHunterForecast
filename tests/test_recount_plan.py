"""A recount finds each batch's photos by their ids, on every SQLite: 3.40 (the image) read every processed photo for
each batch when status could pick the index."""
import re
from pathlib import Path

from chforecast import db, recount


def test_a_batch_is_found_by_photo_id(tmp_path):
    src = Path(recount.__file__).read_text(encoding="utf-8")
    for q in re.findall(r"WHERE (\+?)status = 'done' AND \{db\.TS_OK\}", src):
        assert q == "+"
    con = db.init(tmp_path / "f.db")
    con.execute("PRAGMA foreign_keys = OFF")
    for r in range(300):
        con.execute("INSERT INTO photos (path, size, queued_at, status, ts, camera) VALUES (?, 1, '', 'done', '2026-11-01T07:00:00', 'c')", (f"{r}.jpg",))
    plan = " ".join(r[3] for r in con.execute(
        "EXPLAIN QUERY PLAN SELECT photo_id, camera, ts, ir, source_id, path FROM photos "
        f"WHERE +status = 'done' AND {db.TS_OK} AND photo_id IN (1, 2, 3)"))
    assert "rowid=?" in plan, plan
    con.close()
