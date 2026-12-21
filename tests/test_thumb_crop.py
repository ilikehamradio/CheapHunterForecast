"""Thumbnails are crops around the animal's box: kept inside the photo, so no black bands where the box is near an
edge or the photo is small (models.inside_crop, used by the web app's thumbnails and the teach crops)."""
import io
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from chforecast import db
from chforecast.api import create_app
from chforecast.models import inside_crop, square_crop

H = {"X-API-Token": "test-token"}
W, HT = 400, 300
BOX = 0.15                                   # the box's width and height, as a share of the photo's


def white(w=W, h=HT):
    return Image.new("RGB", (w, h), (255, 255, 255))


def black_lines(im: Image.Image, dark=40) -> list[str]:
    """Rows and columns that are (nearly) all black: the padding a crop past the edge leaves."""
    g = im.convert("L")
    px = g.load()
    out = [f"row {y}" for y in range(g.height) if max(px[x, y] for x in range(g.width)) < dark]
    return out + [f"col {x}" for x in range(g.width) if max(px[x, y] for y in range(g.height)) < dark]


EDGES = {"top-left": (0, 0), "top": (0.5 - BOX / 2, 0), "top-right": (1 - BOX, 0), "right": (1 - BOX, 0.5 - BOX / 2),
         "bottom-right": (1 - BOX, 1 - BOX), "bottom": (0.5 - BOX / 2, 1 - BOX), "bottom-left": (0, 1 - BOX),
         "left": (0, 0.5 - BOX / 2), "middle": (0.5 - BOX / 2, 0.5 - BOX / 2)}


@pytest.mark.parametrize("where", EDGES)
def test_a_box_at_each_edge_and_corner_stays_inside(where):
    x, y = EDGES[where]
    box = (x, y, BOX, BOX)
    assert where == "middle" or black_lines(square_crop(white(), box, pad=0.35))   # the old crop had bands
    im = inside_crop(white(), box, pad=0.35)
    assert im.width == im.height == round(BOX * W * 1.7)                       # same size and shape as before
    assert black_lines(im) == []
    # the animal itself is still in the crop: mark its box red and find all of it
    src = white()
    src.paste((255, 0, 0), (round(x * W), round(y * HT), round((x + BOX) * W), round((y + BOX) * HT)))
    red = dict((c, n) for n, c in inside_crop(src, box, pad=0.35).getcolors()).get((255, 0, 0), 0)
    assert red >= (round(BOX * W) - 1) * (round(BOX * HT) - 1)                  # all of it, give or take rounding


@pytest.mark.parametrize("box", [(0.0, 0.0, 0.9, 0.9), (0.05, 0.6, 0.95, 0.4), (0.4, 0.0, 0.6, 1.0), (0, 0, 1, 1)])
@pytest.mark.parametrize("size", [(400, 300), (300, 400), (60, 20), (1, 1)])
def test_a_window_bigger_than_the_photo_shrinks_to_fit(box, size):
    im = inside_crop(white(*size), box, pad=0.35)
    assert im.width == im.height == min(size)                                 # still square, no padding
    assert black_lines(im) == []


def test_the_models_keep_their_own_crop():
    # the detector/classifier were tuned on square_crop: only what is shown changes
    im = square_crop(white(), (0, 0, BOX, BOX), pad=0.08)
    assert black_lines(im)


def test_a_thumbnail_of_a_box_in_the_corner_has_no_black_bands(service, source):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6), color=(220, 220, 220))
    service.poll_once()
    service.work_once()
    w = db.connect(service.settings.db_path)
    with w:
        w.execute("UPDATE detections SET x = 0.9, y = 0.85, w = 0.1, h = 0.15 WHERE cat = 'animal'")
        pid = w.execute("SELECT photo_id FROM photos").fetchone()[0]
    w.close()
    r = TestClient(create_app(service)).get(f"/web/api/photos/{pid}/thumb", headers=H)
    assert r.status_code == 200
    im = Image.open(io.BytesIO(r.content))
    assert im.width == im.height and black_lines(im) == []
