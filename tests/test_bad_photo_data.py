"""Photos and detections that are missing, sparse, batchy or wrong (bad-data sweep), on a server set up like a
real one left at its defaults: no location, the default time zone, nothing saved in Settings. Never a crash, a NaN
or a silent wrong number; what's wrong is named. Made-up photos only."""
import io
import json
import math
import re
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from chforecast import db, forecast, selfcheck
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from tests.conftest import FakeClassifier, FakeDetector, FakeSource, jpeg

A = {"X-API-Token": "test-token"}
PAGES = ("/api/v1/forecast", "/api/v1/status", "/web/api/season", "/api/v1/visits", "/api/v1/sightings",
         "/api/v1/cameras", "/api/v1/properties")


class NoAnimals:
    def detect(self, im):
        return []


@pytest.fixture
def defaults(tmp_path):
    """A server as most owners leave it: no location, the default time zone, weather on but unreachable here."""
    return Settings(data_dir=tmp_path, source="local:" + str(tmp_path / "photos"), api_token="test-token",
                    weather_enabled=False)


def run(svc):
    svc.poll_once()
    while svc.work_once():
        pass
    with svc.writer() as con:
        fc = forecast.rebuild(con, svc.settings)
        sc = selfcheck.run(con, svc.settings)
        selfcheck.save(con, sc)
    json.dumps(fc, allow_nan=False)
    json.dumps(sc, allow_nan=False, default=selfcheck._jsonable)
    c = TestClient(create_app(svc))
    for p in PAGES:
        r = c.get(p, headers=A)
        assert r.status_code == 200, (p, r.text[:300])
        assert not re.search(r"\bNaN\b|\bInfinity\b", r.text), p
    return fc, c


def test_nothing_at_all(defaults):
    svc = Service(defaults, detector=FakeDetector(), classifier=FakeClassifier(), source=FakeSource())
    fc, c = run(svc)
    assert fc["status"] == "no_data" and fc["animals"] == {}
    assert any("regulations" in n for n in fc["notes"])
    st = c.get("/api/v1/status", headers=A).json()
    assert st["data_as_of"] is None and st["future_photos"] == [] and st["future_note"] is None


def test_photos_but_no_detections(defaults):
    src = FakeSource()
    for d in range(30):
        src.add(f"empty/{d}.jpg", datetime(2026, 11, 1, 6) + timedelta(days=d))
    svc = Service(defaults, detector=NoAnimals(), classifier=FakeClassifier(), source=src)
    fc, _ = run(svc)
    assert fc["animals"] == {}
    for g in fc["skipped"].values():               # each animal says why there's no forecast, in words
        assert g["note"] and "0 so far" in g["note"]


def test_no_detector_installed(defaults):
    src = FakeSource()
    src.add("cam/a.jpg", datetime(2026, 11, 1, 6))
    svc = Service(defaults, detector=None, classifier=None, source=src)
    _, c = run(svc)
    assert c.get("/api/v1/status", headers=A).json()["detector_installed"] is False


def test_a_camera_clock_in_the_future_is_named_and_left_out(defaults):
    src = FakeSource()
    start = datetime(2026, 11, 1)
    for d in range(20):
        src.add(f"ridge/{d}.jpg", start + timedelta(days=d, hours=6))
    for d in range(5):
        src.add(f"creek/{d}.jpg", datetime(2099, 1, 1, 6) + timedelta(days=d))     # its clock was never set right
    svc = Service(defaults, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    fc, c = run(svc)
    assert fc["data_as_of"].startswith("2026-11-20")           # not 2099
    note = [n for n in fc["notes"] if "future" in n]
    assert note and "Creek" in note[0] and "2099-01-05" in note[0] and "clock" in note[0]
    st = c.get("/api/v1/status", headers=A).json()
    assert st["data_as_of"].startswith("2026-11-20")
    assert [f["camera"] for f in st["future_photos"]] == ["creek"] and st["future_photos"][0]["photos"] == 5
    assert "Photo times wrong?" in st["future_note"]
    # one 2099 photo must not make every later photo look "late" and re-run the self-check again and again
    m = selfcheck.load(svc.reader())
    assert m["photo_max_ts"].startswith("2026-11-20")
    src.add("ridge/later.jpg", start + timedelta(days=21, hours=6))
    svc.poll_once()
    svc.work_once()
    assert not selfcheck.late_photos(svc.reader(), m)


def test_an_sd_card_dumped_weeks_late_reruns_the_check(defaults):
    src = FakeSource()
    start = datetime(2026, 10, 1)
    for d in range(20, 40):
        src.add(f"ridge/{d}.jpg", start + timedelta(days=d, hours=6))
    svc = Service(defaults, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    run(svc)
    m = selfcheck.load(svc.reader())
    for d in range(0, 20):                                   # the card from three weeks ago, pulled today
        src.add(f"creek/{d}.jpg", start + timedelta(days=d, hours=17))
    svc.poll_once()
    while svc.work_once():
        pass
    assert selfcheck.late_photos(svc.reader(), m)
    run(svc)


@pytest.mark.parametrize("case", ["one_photo", "same_second", "one_week", "long_gap", "night_only", "motion_only"])
def test_sparse_and_batchy_data(defaults, case):
    src = FakeSource()
    t0 = datetime(2026, 11, 1, 6)
    if case == "one_photo":
        src.add("a/1.jpg", t0)
    elif case == "same_second":
        for i in range(40):
            src.add(f"a/{i}.jpg", t0, color=(90, 120, (60 + i) % 255))
    elif case == "one_week":
        for h in range(0, 7 * 24, 3):
            src.add(f"a/{h}.jpg", t0 + timedelta(hours=h))
    elif case == "long_gap":
        for d in list(range(5)) + list(range(60, 65)):
            src.add(f"a/{d}.jpg", t0 + timedelta(days=d))
    elif case == "night_only":
        for d in range(25):
            src.add(f"a/{d}.jpg", t0.replace(hour=2) + timedelta(days=d))
    else:                                                    # a camera that only writes when something moves
        for d in range(0, 40, 4):
            src.add(f"a/{d}.jpg", t0 + timedelta(days=d, minutes=d))
    svc = Service(defaults, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    fc, _ = run(svc)
    for a in fc["animals"].values():
        for w in a.get("windows", []):
            assert w["p"] is None or 0 <= w["p"] <= 1
        assert all(h["p"] is None or (0 <= h["p"] <= 1 and math.isfinite(h["p"])) for h in a.get("hours", []))
    for g in fc["skipped"].values():
        assert g["note"].strip()


def test_duplicate_photos_count_once(defaults):
    src = FakeSource()
    for d in range(5):
        b = jpeg(datetime(2026, 11, 1, 6) + timedelta(days=d))
        src.files[f"a/{d}.jpg"] = b
        src.files[f"a/copy-of-{d}.jpg"] = b
    svc = Service(defaults, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    _, c = run(svc)
    q = c.get("/api/v1/status", headers=A).json()["queue"]
    assert q["done"] == 5 and q["duplicates"] == 5


def test_corrupt_and_odd_files_are_errors_not_crashes(defaults):
    src = FakeSource()
    good = jpeg(datetime(2026, 11, 2, 7))
    src.files["a/zero.jpg"] = b""
    src.files["a/text.jpg"] = b"this is not a photo"
    src.files["a/cut.jpg"] = good[:300]
    b = io.BytesIO()
    Image.new("RGB", (8, 8)).save(b, "PNG")
    src.files["a/png.jpg"] = b.getvalue()                    # a PNG with a .jpg name
    for when in ("2026:02:30 06:00:00", "0000:00:00 00:00:00", "garbage", "2026:11:01 25:61:00", ""):
        im, ex, out = Image.new("RGB", (32, 32)), Image.Exif(), io.BytesIO()
        ex[306] = when
        im.save(out, "JPEG", exif=ex)
        src.files[f"a/exif-{len(src.files)}.jpg"] = out.getvalue()
    src.files["a/good.jpg"] = good
    svc = Service(defaults, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    for _ in range(4):                                        # retries too
        run(svc)
    st = dict(svc.reader().execute("SELECT path, status FROM photos").fetchall())
    assert st["a/good.jpg"] == "done" and st["a/zero.jpg"] == "error"
    assert "queued" not in st.values() and "processing" not in st.values()


def test_a_removed_camera_leaves_the_forecast_working(defaults):
    src = FakeSource()
    for d in range(20):
        src.add(f"a/{d}.jpg", datetime(2026, 11, 1, 6) + timedelta(days=d))
        src.add(f"b/{d}.jpg", datetime(2026, 11, 1, 17) + timedelta(days=d))
    svc = Service(defaults, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    run(svc)
    for k in [k for k in src.files if k.startswith("b/")]:
        del src.files[k]
    run(svc)


def test_future_cutoff_is_a_day_or_two_ahead():
    now = datetime.now()
    cut = datetime.fromisoformat(db.future_cutoff())
    assert timedelta(days=1) < cut - now <= timedelta(days=2, minutes=1)
    assert db.future_note([]) is None
    one = db.future_note([{"camera": "c", "name": "Creek", "photos": 1, "newest": "2099-01-01T06:00:00"}])
    assert "1 photo from Creek is dated" in one
