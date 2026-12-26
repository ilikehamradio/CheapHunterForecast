"""Made-up demo data with a stump and a salt block the server takes for animals (statics.py), for objects.cjs's shots.

    .venv/bin/python tools/screenshots/objects_demo.py DIR      (DIR: made by tools/demo_db.py --fake --photos)

Adds photos to one demo camera: two of the demo photos with a drawn stump or salt block in them, stored as boxes the
model called a doe or a raccoon, with made-up embeddings that are alike. No model runs, no network.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from chforecast import db, pipeline, recount  # noqa: E402
from chforecast.config import Settings  # noqa: E402

PHOTOS = ROOT / "tools" / "screenshots" / "demo-photos"
STUMP, SALT = (0.20, 0.30, 0.13, 0.26), (0.55, 0.62, 0.10, 0.13)


def scene(kind: str, rng, light: float) -> Image.Image:
    im = Image.open(PHOTOS / "turkey-03.webp").convert("RGB").resize((1280, 720))
    im.paste(im.crop((0, 0, 640, 720)).transpose(Image.Transpose.FLIP_LEFT_RIGHT), (640, 0))      # without its turkeys
    x, y, w, h = STUMP if kind == "stump" else SALT
    X, Y, W, H = x * 1280, y * 720, w * 1280, h * 720
    top = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(top)
    if kind == "stump":
        d.polygon([(X + W * .22, Y + H * .16), (X + W * .78, Y + H * .16), (X + W * .84, Y + H * .75), (X + W, Y + H * .95),
                   (X, Y + H * .95), (X + W * .16, Y + H * .75)], fill=(92, 70, 52, 255))
        for i in range(9):
            a = X + W * (.24 + .06 * i)
            d.line((a, Y + H * .2, a + rng.integers(-5, 5), Y + H * .9), fill=(64, 47, 36, 255), width=3)
        d.ellipse((X + W * .2, Y + H * .03, X + W * .8, Y + H * .29), fill=(168, 138, 104, 255), outline=(80, 60, 45, 255), width=3)
        for k in (.1, .17, .23):
            d.ellipse((X + W * (.2 + k), Y + H * (.03 + k * .43), X + W * (.8 - k), Y + H * (.29 - k * .43)), outline=(120, 95, 70, 255), width=2)
    else:
        d.rounded_rectangle((X + W * .08, Y + H * .2, X + W * .92, Y + H * .95), 14, fill=(214, 206, 200, 255))
        d.polygon([(X + W * .1, Y + H * .24), (X + W * .25, Y + H * .05), (X + W * .98, Y + H * .05), (X + W * .9, Y + H * .24)], fill=(236, 230, 226, 255))
        d.ellipse((X + W * .3, Y + H * .4, X + W * .62, Y + H * .72), fill=(190, 178, 170, 255))
    noise = Image.fromarray((rng.normal(128, 26, (720, 1280))).clip(0, 255).astype("uint8")).convert("RGB")
    lit = Image.blend(top.convert("RGB"), noise, 0.16)
    im.paste(lit, (0, 0), top.getchannel("A").filter(ImageFilter.GaussianBlur(1.6)))
    return im.point(lambda v: int(min(255, v * light)))


def main(data: Path) -> None:
    con = db.init(data / "forecast.db")
    s = Settings(data_dir=data, tz="America/Denver", lat=33.30, lon=-108.45)
    cam = con.execute("SELECT camera FROM photos WHERE status = 'done' GROUP BY camera ORDER BY count(*) DESC").fetchone()[0]
    last = datetime.fromisoformat(con.execute("SELECT max(ts) FROM photos WHERE camera = ?", (cam,)).fetchone()[0])
    rng = np.random.default_rng(3)
    for kind, box, label, n in (("stump", STUMP, "doe", 11), ("salt", SALT, "raccoon", 5)):
        base = rng.normal(size=512)
        base /= np.linalg.norm(base)
        for i in range(n):
            t = (last - timedelta(days=i)).replace(hour=9 + i % 6, minute=(7 * i) % 60, second=0, microsecond=0)
            path = f"{cam}/{kind}-{i:02d}.jpg"
            f = data / "photos" / path
            f.parent.mkdir(parents=True, exist_ok=True)
            scene(kind, rng, 0.8 + 0.08 * (i % 5)).save(f, quality=88)
            side = rng.normal(size=512)
            side -= (side @ base) * base
            side /= np.linalg.norm(side)
            alike = 1.0 if i == 0 else 0.985 if i % 4 else 0.93
            with con:
                pid = con.execute("INSERT INTO photos (path, size, status, camera, ts, ir, queued_at, processed_at) VALUES "
                                  "(?, ?, 'done', ?, ?, 0, '', '')", (path, f.stat().st_size, cam, t.strftime(pipeline.ISO))).lastrowid
                det = con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                                  "VALUES (?, 'animal', 0.74, ?, ?, ?, ?, ?, 0.71, 'model')", (pid, *box, label)).lastrowid
                con.execute("INSERT OR REPLACE INTO embeddings VALUES (?, ?)",
                            (det, pipeline.pack(alike * base + np.sqrt(1 - alike ** 2) * side)))
    recount.recount(con, s, requeue=False)
    con.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
