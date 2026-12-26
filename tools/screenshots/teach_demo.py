"""A demo server for screenshots of the Teach page, from MADE-UP data only.

Builds `tools/demo_db.py --fake` data in DIR with the real trail-camera photos of demo-photos/ (the project
author's own, with their boxes; without that folder its animal photos are redrawn as simple cartoon silhouettes: a
brown deer shape, with antlers for bucks, gray blobs for raccoons...), stores made-up embeddings for every box (near the
starter head's direction for the box's label, plus noise, so the guesses are a believable mix), and serves it on
127.0.0.1:PORT with the starter head and no models. No archive, no network.

    .venv/bin/python tools/screenshots/teach_demo.py DIR [--port 8767]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from chforecast import db, models, pipeline  # noqa: E402

TOKEN = "demo-admin-token-not-real"
COLORS = {"buck": (120, 85, 55), "doe": (135, 95, 60), "fawn": (150, 105, 65), "deer": (125, 90, 58),
          "raccoon": (110, 110, 110), "turkey": (45, 40, 35), "coyote": (150, 130, 100)}


class NoEmbedder:
    """Stands in for the ONNX session: every demo box already has its embedding, so it never runs."""
    def get_inputs(self):
        return [SimpleNamespace(name="pixels")]

    def run(self, *_):
        raise RuntimeError("the demo has no embedder")


def draw(path: Path, boxes, rng):
    im = Image.new("RGB", (640, 360), (70 + rng.integers(-8, 8), 92 + rng.integers(-8, 8), 58))
    d = ImageDraw.Draw(im)
    for _ in range(25):                                       # grass and leaves
        x, y = rng.integers(0, 640), rng.integers(180, 360)
        d.line((x, y, x + rng.integers(-6, 6), y - rng.integers(8, 30)), fill=(60, 110, 50), width=2)
    for x, y, w, h, lab in boxes:
        X, Y, W, H = x * 640, y * 360, w * 640, h * 360
        c = COLORS.get(lab, (100, 90, 80))
        d.ellipse((X + W * .1, Y + H * .35, X + W * .8, Y + H * .75), fill=c)              # body
        d.ellipse((X + W * .7, Y + H * .15, X + W * .95, Y + H * .4), fill=c)              # head
        for lx in (.2, .35, .6, .72):
            d.line((X + W * lx, Y + H * .7, X + W * lx, Y + H * .98), fill=c, width=3)     # legs
        if lab == "buck":
            d.line((X + W * .8, Y + H * .17, X + W * .7, Y), fill=(225, 215, 190), width=3)
            d.line((X + W * .88, Y + H * .17, X + W * .98, Y + H * .02), fill=(225, 215, 190), width=3)
        if lab == "fawn":
            for _ in range(6):
                sx, sy = X + W * rng.uniform(.2, .7), Y + H * rng.uniform(.4, .65)
                d.ellipse((sx, sy, sx + 4, sy + 4), fill=(240, 235, 220))
    im.save(path, "JPEG", quality=85)


def build(data: Path, drawn: bool = False):
    real = Path(__file__).resolve().parent / ("no-photos" if drawn else "demo-photos")
    subprocess.run([sys.executable, str(ROOT / "tools" / "demo_db.py"), str(data), "--fake"]
                   + (["--photos", str(real)] if (real / "photos.json").exists() else []), check=True)
    con = db.init(data / "forecast.db")
    classes, W, _ = models.read_head(models.STARTER)
    Wn = W / np.linalg.norm(W, axis=1, keepdims=True)
    rng = np.random.default_rng(7)
    sex = {k: (lambda u: u / np.linalg.norm(u))(rng.normal(size=W.shape[1])) for k in ("buck", "doe", "fawn")}
    seeded = {"buck": 0, "doe": 0, "fawn": 0}
    by_photo = {}
    for r in con.execute("SELECT d.det_id, d.photo_id, p.path, d.x, d.y, d.w, d.h, d.label FROM detections d "
                         "JOIN photos p USING (photo_id) WHERE d.cat = 'animal'"):
        by_photo.setdefault((r["photo_id"], r["path"]), []).append(r)
    with con:
        for (pid, path), rows in by_photo.items():
            if not (real / "photos.json").exists():          # no real photos: cartoons
                f = data / "photos" / path
                draw(f, [(r["x"], r["y"], r["w"], r["h"], r["label"]) for r in rows], rng)
                con.execute("UPDATE photos SET size = ? WHERE photo_id = ?", (f.stat().st_size, pid))
            for r in rows:
                lab = r["label"] if r["label"] in classes else "raccoon"
                v = Wn[classes.index(lab)] + rng.normal(scale=0.06, size=W.shape[1])
                if lab in sex:                                       # the starter says "deer" for all of them
                    v = v + 0.5 * sex[lab]
                v = pipeline.pack(v / np.linalg.norm(v))
                con.execute("INSERT OR REPLACE INTO embeddings (det_id, vec) VALUES (?, ?)", (r["det_id"], v))
                if lab in seeded and seeded[lab] < {"buck": 31, "doe": 34, "fawn": 6}[lab]:
                    seeded[lab] += 1                                 # made-up earlier taps
                    con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at) "
                                "VALUES (?, ?, ?, ?, '2026-12-01T12:00:00')", (r["det_id"], pid, lab, v))
                con.execute("UPDATE detections SET label = NULL WHERE det_id = ?", (r["det_id"],))
    con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--drawn", action="store_true", help="only drawn animals, no trail-camera photos")
    a = ap.parse_args()
    if not (a.data_dir / "forecast.db").exists():
        build(a.data_dir, a.drawn)
    os.environ.update(DATA_DIR=str(a.data_dir), PHOTO_SOURCE=f"local:{a.data_dir / 'photos'}", API_TOKEN=TOKEN,
                      WEATHER_ENABLED="false", LAT="33.30", LON="-108.45", TZ="America/Denver",
                      PUBLIC_URL="https://forecast.example.com", MODELS_DIR=str(a.data_dir / "no-models"))
    import uvicorn

    from chforecast import teach
    from chforecast.api import create_app
    from chforecast.config import Settings
    from chforecast.service import Service
    s = Settings.from_env()
    head, kind = models.head_for(s.models_dir, s.data_dir)
    svc = Service(s, detector=None, classifier=models.Classifier(None, session=NoEmbedder(), head=head, kind=kind))
    con = svc.reader()
    teach.reclassify(con, svc.classifier)          # label every box with the starter, as a new install would
    with con:
        con.execute("UPDATE detections SET label = 'doe', label_prob = 0.5 WHERE cat = 'animal' AND label IS NULL")
    from chforecast import recount
    recount.recount(con, s)
    app = create_app(svc)
    app.router.on_startup.append(svc.start)
    app.router.on_shutdown.append(svc.stop)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
