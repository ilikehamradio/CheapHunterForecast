import io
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
