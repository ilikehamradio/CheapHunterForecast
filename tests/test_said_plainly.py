"""What the pages say when something is missing or late: a photo without a date (at upload, by name), photos dated in the
future (left out of Patterns, with the notice), a camera whose newest photos aren't in (named beside the counts), a
property that uses the server's location, and settings by the names on the page. Made-up photos only."""
import io
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from chforecast import db, extract, forecast
from chforecast import fcmodel as M
from chforecast.admin_web import FIELD_NAMES, plain_errors
from chforecast.api import create_app
from tests.conftest import jpeg
from tests.test_uploads import begin, lib, lib_settings, put  # noqa: F401

A = {"X-API-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
APP, CSS = (WEB / "app.js").read_text(), (WEB / "app.css").read_text()
NOW = datetime.now().replace(minute=0, second=0, microsecond=0)
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def run_js(js):
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def undated(stamp=None):
    im, ex, buf = Image.new("RGB", (64, 36), (90, 120, 60)), Image.Exif(), io.BytesIO()
    if stamp is not None:
        ex[306] = stamp
    im.save(buf, "JPEG", exif=ex)
    return buf.getvalue()


# ------------------------------------------------------------------ 1. a photo without a date
@pytest.mark.parametrize("stamp", [None, "", "junk", "0000:00:00 00:00:00", "2026:13:45 99:99:99", "1899:01:01 06:00:00"])
def test_a_photo_without_a_date_is_refused_at_upload_by_name(lib, stamp):  # noqa: F811
    svc, client, folder = lib
    imp = begin(client, files=2).json()["id"]
    r = put(client, imp, "IMG_0007.JPG", undated(stamp))
    assert r.status_code == 200
    got = r.json()
    assert got["result"] == "failed" and got["reason"] == "no_date" and "no date" in got["message"]
    assert "wasn't saved" in got["message"] and "EXIF" not in got["message"]
    assert not [p for p in folder.rglob("*") if p.is_file()]                      # nothing kept, nothing half-written
    assert put(client, imp, "IMG_0008.JPG", jpeg(datetime(2026, 10, 3, 6))).json()["result"] == "added"
    con = svc.reader()
    assert con.execute("SELECT count(*) FROM photos").fetchone()[0] == 1          # no silent failure waiting in line
    run = svc.hub.get(imp)
    assert run.files_failed == 1 and run.files_done == 1 and run.error.startswith("IMG_0007.JPG: The photo has no date")


def test_the_check_at_upload_agrees_with_reading_the_photo(tmp_path):
    cases = [undated(), undated("junk"), undated("2026:10:03 06:00:00"), jpeg(datetime(2026, 1, 2, 3)), b"", b"not a photo",
             jpeg(datetime(2026, 1, 2, 3))[:200]]
    for i, data in enumerate(cases):
        for name in ("IMG_1.JPG", "20261003_061500.jpg", "20269999_061500.jpg", "MFDC0001.JPG"):
            p = tmp_path / f"{i}.jpg"
            p.write_bytes(data)
            try:
                found = extract.read_photo(data, name).cam_time is not None
            except Exception:
                found = False
            assert extract.has_time(p, name) == found or i == 6, (i, name)       # 6: cut short, its header still reads


@node
def test_the_upload_page_names_the_photos_without_a_date():
    out = run_js("""globalThis.window = globalThis; window.chfToast = {send() {}}; globalThis.document = {addEventListener() {}};
globalThis.addEventListener = () => {}; require(%s); const U = window.chfUpload, many = n => Array.from({length: n}, (_, i) => "P" + i + ".JPG");
console.log(JSON.stringify([U.noDate([]), U.noDate(["<b>.JPG"]), U.noDate(many(9)), U.noDate(many(900)),
  U.summary({added: 2, already: 0, not_photo: 0, too_big: 0, no_date: 3, failed: 0})]));""" % json.dumps(str(WEB / "upload.js")))
    assert out[0] == "" and "&lt;b&gt;.JPG" in out[1] and "This photo has no date in it, so it wasn’t saved" in out[1]
    assert "3 more" in out[2] and all(f"P{i}.JPG" in out[2] for i in range(9))
    assert out[3].count("<li>") == 500 and "And 400 more" in out[3]
    assert "3 without a date" in out[4] and "failed" not in out[4]


# ------------------------------------------------------------------ 2. photos dated in the future, and 3. a camera behind
def fill(service, source, cams, hours=(6, 18)):
    """cams: {camera: days ago of each photo day}."""
    for i, (cam, days) in enumerate(cams.items()):          # (a color each: the same picture twice is one photo)
        for d in days:
            for h in hours:
                source.add(f"{cam}/{d}-{h}.jpg", (NOW - timedelta(days=d)).replace(hour=h), color=(90, 120, 60 + 20 * i))
    service.poll_once()
    while service.work_once():
        pass
    return TestClient(create_app(service))


def season(client):
    r = client.get("/web/api/season", headers=A)
    assert r.status_code == 200, r.text
    return r.json()


def test_photos_dated_in_the_future_are_left_out_of_patterns(service, source):
    client = fill(service, source, {"ridge": range(1, 21)})
    before = season(client)
    assert before["future_note"] is None
    for d in range(6):
        source.add(f"creek/{d}.jpg", datetime(2099, 1, 1, 12) + timedelta(days=d))
    after = season(fill(service, source, {}))
    assert "Creek" in after["future_note"] and "Patterns" in after["future_note"]
    for k in ("tiles", "summary", "tod", "newest"):        # "Newest photo … up to date" isn't one from 2099
        assert after[k] == before[k], k
    assert before["newest"] == before["last"] and after["last"].startswith("2099") and "S.newest ?" in APP
    # a server whose only photos are from the future: no counts, still the notice, no error
    with service.writer() as con:
        con.execute("DELETE FROM sightings WHERE camera = 'ridge'")
        con.execute("UPDATE photos SET status = 'error', ts = NULL WHERE camera = 'ridge'")
    only = season(client)
    assert only["newest"] is None and only["tiles"]["photos"] == 0 and only["future_note"] and not only["summary"]
    assert "S.future_note" in APP


def behind(service, sel=None, now=NOW):
    con = service.reader()
    cams = {r[0] for r in con.execute("SELECT camera FROM cameras")}
    return M.behind(con, cams if sel is None else sel, db.future_cutoff(service.settings.zone), now)


def test_the_camera_that_is_behind_is_named_with_its_newest_photo(service, source):
    client = fill(service, source, {"ridge": range(1, 30), "sd card": range(12, 40), "old": range(200, 210)})
    with service.writer() as con:
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('never', 'Never sent', 'x')")
        forecast.rebuild(con, service.settings)
    rows = behind(service)
    assert [r["camera"] for r in rows] == ["sd card"]                 # not one up to date, long gone or without photos
    f = client.get("/api/v1/forecast", headers=A).json()
    day = NOW - timedelta(days=12)
    assert [r["camera"] for r in f["cameras_behind"]] == ["sd card"]
    assert f["cameras_behind"][0]["last_photo"].startswith(day.strftime("%Y-%m-%d"))
    assert f"newest photo is from {day:%b} {day.day}" in f["behind_note"]
    assert not re.search(r"no deer|nothing|didn.t see|saw no", f["behind_note"])       # never a guess at what it saw
    assert behind(service, {"ridge"}) == [] and behind(service, set()) == []           # only the cameras picked
    # logged as taken down: its photos aren't coming
    with service.writer() as con:
        con.execute("INSERT INTO refills (ts, kind, camera) VALUES (?, ?, 'sd card')", (day.strftime("%Y-%m-%dT%H:%M:%S"), M.TAKEN_DOWN))
    assert behind(service) == []


def test_a_wrong_clock_does_not_hide_a_camera_that_is_behind(service, source):
    fill(service, source, {"ridge": range(1, 5), "sd": range(10, 20)})
    with service.writer() as con:
        for i, ts in enumerate(["2099-01-01T06:00:00", "junk", "", None]):
            con.execute("INSERT INTO photos (path, size, status, camera, ts, queued_at) VALUES (?, 1, 'done', 'sd', ?, 'x')", (f"sd/x{i}.jpg", ts))
    rows = behind(service)
    assert [r["camera"] for r in rows] == ["sd"] and rows[0]["last_photo"][:4] != "2099"


def test_the_words_for_cameras_behind():
    row = lambda i: {"name": f"Cam {i}", "last_photo": f"2026-11-0{i}T06:00:00"}  # noqa: E731
    assert M.behind_note([]) is None
    assert M.behind_note([row(1)]).startswith("Cam 1’s newest photo is from Nov 1. Any photos it took since")
    assert "Nov 1 and Cam 2’s newest photo is from Nov 2. Any photos they" in M.behind_note([row(1), row(2)])
    assert "and 1 more camera is behind too" in M.behind_note([row(i) for i in range(1, 5)])
    assert "and 3 more cameras are behind too" in M.behind_note([row(i) for i in range(1, 7)])


def test_a_share_key_is_not_told_which_cameras_are_behind():
    f = forecast.guest_words({"notes": [], "cameras_behind": [{"camera": "x"}], "behind_note": "x"})
    assert "cameras_behind" not in f and "behind_note" not in f
    assert "!GUEST && F && typeof F.behind_note" in APP


# ------------------------------------------------------------------ 5. whose location a property uses
@pytest.mark.parametrize("lat,lon,want", [(None, None, None), (33.30, -108.45, "default")])
def test_a_property_says_whose_location_it_uses(service, source, lat, lon, want):
    service.settings.lat, service.settings.lon = lat, lon
    client = fill(service, source, {"ridge": [1]})
    one = lambda: client.get("/api/v1/properties", headers=A).json()[0]  # noqa: E731
    assert one()["location_from"] == want
    with service.writer() as con:
        con.execute("UPDATE properties SET lat = 33.31, lon = -108.46")
    assert one()["location_from"] == "own"


@node
def test_the_property_line_says_it_in_words():
    fn = re.search(r"^const locFrom = .*$", APP, re.M).group(0)
    out = run_js(fn + """console.log(JSON.stringify([{lat: 1, location_from: "own"}, {lat: null, location_from: "default"},
{lat: null, location_from: "cameras"}, {lat: null, location_from: null}, {}].map(locFrom)));""")
    assert out == ["", "uses the server’s location", "uses its cameras’ location", None, None]


# ------------------------------------------------------------------ 6. names, unsaved changes, the photo, long names
def test_settings_errors_use_the_names_on_the_page(service):
    client = TestClient(create_app(service))
    page = APP + "".join(p.read_text() for p in WEB.glob("*.js") if p.name != "app.js")
    for key, junk in (("visit_gap_minutes", 0), ("visit_gap_minutes", "soon"), ("visit_gap_minutes", 10 ** 9), ("poll_minutes", -1),
                      ("min_animal_conf", 7)):
        r = client.put("/web/api/admin/settings", headers=A, json={key: junk})
        assert r.status_code == 422, (key, junk, r.text)
        assert key not in r.json()["detail"] and FIELD_NAMES[key] in r.json()["detail"], r.text
    assert "Visit gap (min)" in page
    assert plain_errors([{"type": "less_than_equal", "loc": ("body", "other"), "ctx": {"le": 3}}]).startswith("other: ")


def test_the_animals_card_asks_about_changes_not_saved_and_relabeling_keeps_them():
    assert '<form id="spform" data-unsaved>' in APP and '$("spform").onsubmit' in APP
    k = APP.index("function speciesAgain()")
    assert "formDirty(f)" in APP[k:k + 400]


def test_long_names_wrap_and_the_picker_keeps_its_photo():
    assert ".viz-root{overflow-wrap:break-word" in CSS and "-webkit-line-clamp" not in "".join(
        ln for ln in CSS.splitlines() if ".seltree" in ln)
    assert re.search(r"\.fixphoto\{[^}]*position:sticky", CSS)
    assert "fixphoto" in (WEB / "fixanimal.js").read_text()


def test_the_hours_of_a_day_card_stay_on_one_line():
    """Long names break anywhere they must (.viz-root); the narrow hour labels ("12pm") inherit that and must not."""
    css = (WEB / "app.css").read_text()
    assert re.search(r"table\.hstrip tr\.hl td\{[^}]*white-space:nowrap", css)
