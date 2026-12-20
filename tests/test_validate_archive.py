"""tools/validate_archive.py on synthetic data: a made-up forecast.db and a made-up DeerCam-style database."""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from chforecast import db

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("validate_archive", ROOT / "tools" / "validate_archive.py")
va = importlib.util.module_from_spec(spec)
spec.loader.exec_module(va)

# (path, ts, [(cat, conf, bbox, label)])
PHOTOS = [
    ("a/1.jpg", "2026-10-01T07:00:00", [("animal", 0.9, (0.1, 0.1, 0.4, 0.4), "doe"),
                                         ("animal", 0.6, (0.2, 0.2, 0.1, 0.1), "doe")]),     # nested in the first
    ("a/2.jpg", "2026-10-01T07:05:00", [("animal", 0.45, (0.5, 0.5, 0.2, 0.2), "buck")]),     # weak box
    ("a/3.jpg", "2026-10-01T09:00:00", [("animal", 0.25, (0.3, 0.3, 0.1, 0.1), None)]),   # under the floor
    ("a/4.jpg", "2026-10-01T18:00:00", [("animal", 0.8, (0.1, 0.1, 0.2, 0.2), "raccoon"),
                                         ("animal", 0.7, (0.6, 0.6, 0.2, 0.2), "raccoon")]),  # two side by side
]


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    va.main(["prepare", str(d), "--camera", "a=local"])
    con = db.connect(d / "forecast.db")
    with con:
        for path, ts, dets in PHOTOS:
            pid = con.execute("INSERT INTO photos (path, size, status, camera, cam_time, ts, ir, queued_at) "
                              "VALUES (?, 1, 'done', 'a', ?, ?, 0, ?)", (path, ts, ts, ts)).lastrowid
            con.executemany("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0.9, 'model')",
                            [(pid, c, f, *b, lab) for c, f, b, lab in dets])
    con.close()
    return d


@pytest.fixture
def deercam(tmp_path):
    """DeerCam-style database: 1.jpg one doe, 2.jpg nothing, 3.jpg a turkey the server missed, 4.jpg 2 raccoons."""
    p = tmp_path / "DeerCam.db"
    con = sqlite3.connect(p)
    con.executescript("CREATE TABLE visits (visit_id INTEGER PRIMARY KEY);"
                      "CREATE TABLE sightings (sighting_id INTEGER PRIMARY KEY, date TEXT, time TEXT, label TEXT, "
                      "count INTEGER, confidence REAL, id_source TEXT, light TEXT, moon TEXT, image TEXT, camera TEXT);"
                      "INSERT INTO visits VALUES (1), (2), (3);")
    con.executemany("INSERT INTO sightings (date, time, label, count, confidence, id_source, light, moon, image, "
                    "camera) VALUES (?, ?, ?, ?, 0.9, 'model', 'Day', 'New', ?, 'old_a')",
                    [("2026-10-01", "07:00:00", "doe", 1, "a/1.jpg"), ("2026-10-01", "09:00:00", "turkey", 1, "a/3.jpg"),
                     ("2026-10-01", "18:00:00", "raccoon", 2, "a/4.jpg")])
    con.commit()
    con.close()
    return p


def s(tmp_path):
    return va.Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False, visit_gap_minutes=10)


def test_prepare_sets_cameras_and_refuses_an_existing_db(data):
    con = db.connect(data / "forecast.db")
    assert dict(con.execute("SELECT camera, clock FROM cameras").fetchall()) == {"a": "local"}
    with pytest.raises(SystemExit):
        va.main(["prepare", str(data)])


def test_derive_threshold_and_containment(data, tmp_path):
    con = va.memory_copy(data / "forecast.db")
    assert va.derive(con, s(tmp_path), 0.5, None) == 0
    counts = dict(con.execute("SELECT label, sum(count) FROM sightings GROUP BY label").fetchall())
    assert counts == {"doe": 2, "raccoon": 2}                       # nested doe counted twice, weak buck dropped
    assert va.derive(con, s(tmp_path), 0.5, 0.9) == 1
    counts = dict(con.execute("SELECT label, sum(count) FROM sightings GROUP BY label").fetchall())
    assert counts == {"doe": 1, "raccoon": 2}                       # side-by-side raccoons both kept
    va.derive(con, s(tmp_path), 0.4, 0.9)
    assert con.execute("SELECT count(*) FROM visits").fetchone()[0] == 2   # 07:00+07:05 one visit, 18:00 another
    assert va.derive(con, s(tmp_path), 0.7, 0.9) == 0               # only boxes at or above conf are counted
    with pytest.raises(SystemExit):
        va.derive(con, s(tmp_path), 0.2, None)                      # boxes under the run's floor have no label


def test_rules_none_override_and_switches(data, deercam, tmp_path):
    con = db.connect(data / "forecast.db")
    with con:                     # 2.jpg's weak buck becomes a sure box the classifier called "none" (unsure)
        con.execute("UPDATE detections SET conf = 0.9, label = 'none', label_prob = 0.4, alt_label = 'buck', "
                    "alt_prob = 0.3 WHERE label = 'buck'")
    con.close()
    out = tmp_path / "r.json"
    args = ["compare", str(data), "--deercam-db", str(deercam), "--camera-map", "old_a=a", "--json", str(out)]
    va.main(args)
    rep = json.loads(out.read_text())
    assert rep["rules"]["none_override"] is True and rep["result"]["mine"]["class_animals"].get("buck") == 1
    va.main(args + ["--none-override", "off", "--repeat", "off"])
    rep = json.loads(out.read_text())
    assert rep["rules"] == {"repeat_marked": 0, "none_override": False, "none_boxes_without_runner_up": 0}
    assert "buck" not in rep["result"]["mine"]["class_animals"]


def test_photo_agreement_and_species_visits():
    from collections import Counter
    mine = {"x": Counter(doe=1), "y": Counter(), "z": Counter(raccoon=1)}
    ref = {"x": Counter(doe=1), "w": Counter(turkey=1), "z": Counter(none=1)}
    r = va.photo_agreement(mine, ref, ["x", "y", "z", "w"])
    assert (r["tp"], r["fp"], r["fn"], r["tn"]) == (1, 1, 1, 1)
    rows = [{"ts": t, "label": "doe"} for t in ("2026-10-01T07:00:00", "2026-10-01T07:09:00",
                                               "2026-10-01T07:30:00")]
    from datetime import timedelta
    assert len(va.species_visits(rows, ("doe",), timedelta(minutes=10))) == 2


def test_compare_end_to_end(data, deercam, tmp_path, capsys):
    out = tmp_path / "report.json"
    va.main(["compare", str(data), "--deercam-db", str(deercam), "--camera-map", "old_a=a", "--conf", "0.5",
             "--contain", "0.9", "--sweep", "--sweep-range", "0.4:0.6:0.1", "--json", str(out)])
    rep = json.loads(out.read_text())
    res = rep["result"]
    assert rep["clock_check"] == {"a +0 h": 3}
    assert (res["photo"]["tp"], res["photo"]["fp"], res["photo"]["fn"], res["photo"]["tn"]) == (2, 0, 1, 1)
    assert res["mine"]["class_animals"] == {"doe": 1, "raccoon": 2}
    assert rep["deercam"]["class_animals"] == {"doe": 1, "raccoon": 2, "turkey": 1}
    assert rep["deercam"]["visits_in_db"] == 3
    assert [x["conf"] for x in rep["sweep_conf"]] == [0.4, 0.5, 0.6]
    assert rep["sweep_conf"][0]["photo"]["fp"] == 1                 # the weak buck counts at 0.4
    assert "| doe |" in capsys.readouterr().out


def test_person_sweep(data, tmp_path):
    con = db.connect(data / "forecast.db")
    with con:
        con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) "
                    "SELECT photo_id, 'person', 0.7, 0, 0, 0.5, 0.9 FROM photos WHERE path = 'a/2.jpg'")
    scan = {"a/1.jpg": {"dets": []}, "a/2.jpg": {"dets": [{"cat": "person", "conf": 0.6}]},
            "a/4.jpg": {"dets": [{"cat": "person", "conf": 0.55}]}}
    rows = va.person_sweep(va.memory_copy(data / "forecast.db"), scan, [0.5, 0.8])
    assert rows[0] == {"threshold": "deercam", "photos": 2, "trips": 2}
    assert rows[1] == {"threshold": 0.5, "photos": 1, "both": 1, "server_only": 0, "deercam_only": 1, "trips": 1}
    assert rows[2]["photos"] == 0 and rows[2]["trips"] == 0
