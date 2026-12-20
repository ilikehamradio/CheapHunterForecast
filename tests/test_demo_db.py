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
    # public-land demo: no feeder camera, no feeder schedule, no feeder trips
    assert not any("feed" in (c + n).lower() for c, n in con.execute("SELECT camera, name FROM cameras"))
    assert con.execute("SELECT count(*) FROM feeders WHERE enabled").fetchone()[0] == 0
    assert not any("feed" in n.lower() for (n,) in con.execute("SELECT note FROM refills"))
    # the boxes match the sightings, so the server doesn't recount on start and a recount by hand changes nothing
    from chforecast import db, recount
    from chforecast.config import Settings
    assert db.get_meta(con, "count_rules") == str(recount.RULES_VERSION)
    before = con.execute("SELECT count(*), sum(count) FROM visits JOIN sightings USING (visit_id)").fetchone()
    con.close()
    con = db.connect(tmp_path / "forecast.db")
    st = recount.recount(con, Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False))
    assert (st["changed"], st["repeat_marked"], st["requeued"]) == (0, 0, 0)
    assert tuple(con.execute("SELECT count(*), sum(count) FROM visits JOIN sightings USING (visit_id)").fetchone()) == before


PHOTOS = [("10-03-2026/IMG_1.JPG", "2026-10-03T07:00:00"), ("cam_b/261004_180000_PH.jpg", "2026-10-04T18:00:00")]


def make_archive(arch: Path, db_dir: Path):
    data = arch / "_analysis" / "data"
    data.mkdir(parents=True)
    photos = PHOTOS
    (data / "photos.jsonl").write_text("".join(
        f'{{"path": "{p}", "size": 1, "cam_time": "{t}", "dets": []}}\n' for p, t in photos))
    (data / "weather.json").write_text('{"hours": {}}')
    db_dir.mkdir(parents=True, exist_ok=True)
    ref = sqlite3.connect(db_dir / "DeerCam.db")
    ref.execute("CREATE TABLE cameras (camera TEXT, note TEXT)")
    ref.execute("CREATE TABLE sightings (image TEXT, date TEXT, time TEXT, camera TEXT, label TEXT, count INT, "
                "confidence REAL, id_source TEXT, light TEXT, moon REAL)")
    ref.executemany("INSERT INTO sightings VALUES (?, ?, ?, ?, 'doe', 1, 0.9, 'model', 'day', 0.5)",
                    [(photos[0][0], "2026-10-03", "07:00:00", "feed"), (photos[1][0], "2026-10-04", "18:00:00", "trail2")])
    ref.commit()
    ref.close()


def test_archive_camera_ids_come_from_folders(tmp_path):
    """Archive mode: new camera ids are derived from the archive's folders, nothing hard-coded."""
    arch = tmp_path / "archive"
    make_archive(arch, arch)
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "demo_db.py"), str(out), "--archive", str(arch)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    con = sqlite3.connect(out / "forecast.db")
    assert sorted(c for (c,) in con.execute("SELECT camera FROM cameras")) == ["cam_b", "main"]
    assert sorted(c for (c,) in con.execute("SELECT DISTINCT camera FROM sightings")) == ["cam_b", "main"]


def test_archive_needs_a_path(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "demo_db.py"), str(tmp_path)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "--archive" in r.stderr


def test_archive_reference_folder_from_arg_or_env(tmp_path):
    """DeerCam.db and config.json the archive lacks come from --reference or $CHF_REFERENCE, never a fixed path."""
    import json
    import os
    arch, ref = tmp_path / "archive", tmp_path / "private" / "deercam"
    make_archive(arch, ref)
    (ref / "config.json").write_text(json.dumps({"auto_feeder": {"times": ["07:00"], "seconds": 5,
                                                                 "since": "2026-10-01"}}))
    tool = str(ROOT / "tools" / "demo_db.py")
    env = {k: v for k, v in os.environ.items() if k != "CHF_REFERENCE"}
    r = subprocess.run([sys.executable, tool, str(tmp_path / "none"), "--archive", str(arch)],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode != 0 and "DeerCam.db not found" in r.stderr
    for name, args, extra in (("arg", ["--reference", str(ref)], {}), ("env", [], {"CHF_REFERENCE": str(ref)})):
        out = tmp_path / name
        r = subprocess.run([sys.executable, tool, str(out), "--archive", str(arch), "--tz", "America/Denver", *args],
                           capture_output=True, text=True, timeout=120, env={**env, **extra})
        assert r.returncode == 0, r.stderr
        con = sqlite3.connect(out / "forecast.db")
        assert con.execute("SELECT count(*) FROM sightings").fetchone()[0] == 2
        assert con.execute("SELECT enabled, times FROM feeders WHERE property_id = 1").fetchone() == (1, '["07:00"]')
