"""Photo times a trail camera really writes: the hour that happens twice when the clocks go back, the hour that
never happens when they go forward, a camera never set (2000-01-01), one set to the far future, and photos with
no EXIF time, broken EXIF, a cut-off JPEG or zero bytes. None of them stops the queue, the visits or the
forecast. Made-up photos only."""
import io
from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from PIL import Image

from chforecast import forecast
from chforecast.api import create_app
from tests.conftest import jpeg

ADMIN = {"X-API-Token": "test-token"}


def work(svc):
    svc.poll_once()
    while svc.work_once():
        pass


def test_odd_times_and_broken_files_never_stop_the_queue(service, source):
    times = {"dst/back_1.JPG": datetime(2026, 11, 1, 1, 30), "dst/back_2.JPG": datetime(2026, 11, 1, 1, 45),
             "dst/fwd.JPG": datetime(2026, 3, 8, 2, 30), "dst/unset.JPG": datetime(2000, 1, 1, 0, 0),
             "dst/future.JPG": datetime(2099, 12, 31, 23, 59), "dst/newyear.JPG": datetime(2026, 12, 31, 23, 59, 59),
             "dst/leap.JPG": datetime(2028, 2, 29, 12, 0)}
    for p, t in times.items():
        source.add(p, t)
    b = io.BytesIO()
    Image.new("RGB", (64, 48), (90, 120, 60)).save(b, "JPEG")       # no EXIF at all
    source.files["dst/noexif.JPG"] = b.getvalue()
    good = jpeg(datetime(2026, 11, 2, 7, 0))
    source.files["dst/cut.JPG"] = good[: len(good) // 2]             # the card pulled mid-write
    source.files["dst/zero.JPG"] = b""
    source.files["dst/badexif.JPG"] = good.replace(b"Exif", b"Exif\x00\xff\xff\xff\xff", 1)
    for _ in range(4):                                               # the retries too
        work(service)
    con = service.reader()
    st = dict(con.execute("SELECT path, status FROM photos").fetchall())
    assert set(st) == set(source.files) and "queued" not in st.values() and "processing" not in st.values(), st
    assert st["dst/zero.JPG"] == "error" and st["dst/back_1.JPG"] == "done" and st["dst/fwd.JPG"] == "done"
    forecast.rebuild(con, service.settings)                          # weather off: no network
    c = TestClient(create_app(service))
    for path in ("/api/v1/forecast", "/api/v1/visits", "/api/v1/sightings", "/web/api/season"):
        assert c.get(path, headers=ADMIN).status_code == 200, path
