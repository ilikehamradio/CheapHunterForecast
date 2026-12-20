"""tools/demo_db.py --fake: a made-up multi-property database for developing the web app (no network)."""
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_fake_demo_db(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "demo_db.py"), str(tmp_path), "--fake", "--days", "20"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    con = sqlite3.connect(tmp_path / "forecast.db")
    assert [x[0] for x in con.execute("SELECT name FROM properties ORDER BY property_id")] == [
        "West Fork", "Clear Creek", "North ridge"]
    # visits never span properties, and every property got a forecast of its own
    for pid, cams in con.execute("SELECT property_id, group_concat(DISTINCT cameras) FROM visits GROUP BY 1"):
        own = {c for (c,) in con.execute("SELECT camera FROM cameras WHERE property_id = ?", (pid,))}
        assert set(cams.replace(",", " ").split()) <= own
    assert con.execute("SELECT count(*) FROM forecasts").fetchone()[0] == 4
    path, size = con.execute("SELECT path, size FROM photos LIMIT 1").fetchone()
    assert (tmp_path / "photos" / path).stat().st_size == size
