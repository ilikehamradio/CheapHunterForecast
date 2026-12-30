import json
import io
import ipaddress
import socket
from datetime import datetime

import pytest
from PIL import Image

from chforecast.config import Settings
from chforecast.models import Det
from chforecast.sources import Entry, _filter


def jpeg(ts: datetime, color=(90, 120, 60)) -> bytes:
    im = Image.new("RGB", (320, 180), color)
    ex = Image.Exif()
    ex[306] = ts.strftime("%Y:%m:%d %H:%M:%S")
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex)
    return buf.getvalue()


# The made-up demo season (tools/demo_db.py --fake) is built as if it were this moment, and every test that uses it
# runs with the forecast's clock pinned to the same moment: what those tests see never depends on the day they run.
DEMO_NOW = "2026-12-25T21:00"                # in the demo's time zone
DEMO_TZ = "America/Denver"


@pytest.fixture(autouse=True)
def _demo_clock(request):
    """Pins the clock for a test that uses the demo season. A test that pins it itself and forgets to let it run
    again fails itself here (at its own teardown), and the clock runs again for the next test either way."""
    from chforecast import clock
    clock.pin(None)
    if "demo" in request.fixturenames:
        from zoneinfo import ZoneInfo
        clock.pin(datetime.fromisoformat(DEMO_NOW).replace(tzinfo=ZoneInfo(DEMO_TZ)))
        try:
            yield
        finally:
            clock.pin(None)
        return
    yield
    left = clock.pinned()
    clock.pin(None)
    if left is not None:
        pytest.fail(f"{request.node.name} left the clock pinned at {left.isoformat()}: call clock.pin(None) when "
                    "done (or use a fixture that does)", pytrace=False)


_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex


def _local_only(addr):
    host = addr[0] if isinstance(addr, tuple) else None
    if host is None or host in ("localhost", "testserver"):
        return
    try:
        if ipaddress.ip_address(host.split("%")[0]).is_loopback:
            return
    except ValueError:
        pass
    raise OSError(f"tests must not reach the internet (tried {host})")


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """No test may reach anything but this machine: Python sockets may only connect to loopback, and every program
    the tests start (rclone above all) gets a proxy that doesn't exist, so a web request to a real provider fails
    at once instead of reaching it. Local servers (rclone serve on 127.0.0.1) are exempt through NO_PROXY."""
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(k, "http://127.0.0.1:9")
    for k in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(k, "127.0.0.1,localhost,::1")

    def connect(self, addr):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            _local_only(addr)
        return _real_connect(self, addr)

    def connect_ex(self, addr):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            _local_only(addr)
        return _real_connect_ex(self, addr)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)


class FakeSource:
    def __init__(self):
        self.files: dict[str, bytes] = {}

    def add(self, path, ts, **kw):
        self.files[path] = jpeg(ts, **kw)

    def describe(self):
        return "fake"

    def list(self):
        return _filter([Entry(p, len(b)) for p, b in self.files.items()])

    def read(self, path):
        return self.files[path]


class FakeDetector:
    """One animal in every photo; a person too if the photo is mostly red."""
    def detect(self, im):
        dets = [Det("animal", 0.9, (0.2, 0.2, 0.3, 0.3))]
        if im.getpixel((5, 5))[0] > 200:
            dets.append(Det("person", 0.9, (0.6, 0.1, 0.2, 0.6)))
        return dets


class FakeClassifier:
    def classify(self, crop):
        return "doe", 0.8, "model"


def sorter_tested(d, right: int = 9, tested: int = 10) -> None:
    """The data folder of an owner whose own trained sorter was tested on bucks and does (forecast.mixes_up_bucks)."""
    (d / "trained_classifier.json").write_text(json.dumps({"estimate": {"trained": {"by_sex": {k: {"tested": tested, "right": right} for k in ("buck", "doe")}}}}))


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, source="local:" + str(tmp_path / "photos"), tz="America/Denver",
                    weather_enabled=False, api_token="test-token")


@pytest.fixture
def source():
    return FakeSource()


@pytest.fixture
def service(settings, source):
    from chforecast.service import Service
    return Service(settings, detector=FakeDetector(), classifier=FakeClassifier(), source=source)


def api_routes(app) -> list[tuple[str, str]]:
    """(method, path) of every API route, routers included. Newer FastAPI keeps included routers as one lazy
    entry in app.routes, so walk into them."""
    from fastapi.routing import APIRoute
    out = []

    def walk(routes, prefix=""):
        for r in routes:
            if isinstance(r, APIRoute):
                out.extend((m, prefix + r.path) for m in r.methods if m != "HEAD")
            elif hasattr(r, "original_router"):
                ctx = getattr(r, "include_context", None)
                walk(r.original_router.routes, prefix + (getattr(ctx, "prefix", "") or ""))
    walk(app.routes)
    return sorted(set(out))


@pytest.fixture(autouse=True)
def _no_real_model_downloads(monkeypatch):
    """No test may reach github.com: a download nobody pointed at a local server goes to a closed port."""
    monkeypatch.setenv("CHF_MODELS_URL", "http://127.0.0.1:9/no-downloads-in-tests")


@pytest.fixture(autouse=True)
def _hermetic_storage(tmp_path_factory, monkeypatch):
    """Storage, hardware and the SD-card add-on never look at this machine: /drive, /proc, /sys and the add-on's
    socket all point into an empty temporary folder."""
    base = tmp_path_factory.mktemp("host")
    monkeypatch.setenv("CHF_DRIVE_DIR", str(base / "drive"))
    monkeypatch.setenv("CHF_HOST_ROOT", str(base / "root"))
    monkeypatch.setenv("CHF_SDCARD_SOCKET", str(base / "run" / "sdcard.sock"))
    monkeypatch.delenv("DRIVE_LABEL", raising=False)
    monkeypatch.delenv("SFTP_ALLOW_ANY_ADDRESS", raising=False)


@pytest.fixture(autouse=True)
def _no_rclone_left_running():
    """A shared rclone connection (sources/pool.py) a test started and didn't stop is stopped when the test ends.
    pool._running is one list for the whole process: rclone processes left from earlier tests stayed in it (and
    running) until pytest exited, so a test that checks it saw other tests' connections, depending on the order."""
    from chforecast.sources import pool
    before = set(pool._running)
    yield
    for s in list(pool._running):
        if s not in before and s.running():
            s.stop()
