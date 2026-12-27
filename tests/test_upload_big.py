"""A big upload through the real web page: 300 made-up photos in Settings → Photos → Upload photos, in headless
Chromium (tools/screenshots/upload_big.cjs). The page must answer at once when they're picked, show bytes, speed and
time left, keep its memory small and never stall, end with a summary and a toast, send only the new ones when the
same photos are picked again, wait out a dropped connection, and say what got through after a reload mid-upload.

Runs with the browser layout check (CHF_LAYOUT=1, Playwright from tools/screenshots). Made-up photos (noise, a few
hundred KB to a few MB each: CHF_UPLOAD_MB) and a throwaway server on 127.0.0.1 only."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "demo-admin-token-not-a-real-secret"


def photos(where: Path, n: int, mb: float) -> None:
    """n distinct JPEGs of about mb MB each: a few noise images, each copy made unique by a comment segment."""
    from PIL import Image
    side = int((mb * 1e6 / 1.2 / 3) ** 0.5 * 2.05)          # noise at quality 85: about mb MB each
    bases, ex = [], Image.Exif()
    ex[306] = "2026:10:03 06:41:12"                         # (a photo without a date isn't saved)
    for i in range(3):
        p = where / f"base{i}.jpg"
        Image.frombytes("RGB", (side + 64 * i, side), os.urandom((side + 64 * i) * side * 3)).save(p, quality=85, exif=ex)
        bases.append(p.read_bytes())
        p.unlink()
    for k in range(n):
        b, tag = bases[k % 3], f"made-up test photo {k}".encode()
        (where / f"IMG_{k:04d}.JPG").write_bytes(b[:2] + b"\xff\xfe" + (len(tag) + 2).to_bytes(2, "big") + tag + b[2:])


@pytest.mark.skipif(os.environ.get("CHF_LAYOUT") != "1", reason="browser check: set CHF_LAYOUT=1 (needs node, Playwright)")
def test_a_big_upload_through_the_page(tmp_path):
    tools = Path(os.environ.get("SHOTS_TOOLS", Path.home() / ".cache" / "chforecast-screenshots"))
    if not (shutil.which("node") and (tools / "node_modules" / "playwright").is_dir()):
        pytest.skip("Playwright is not installed: run tools/screenshots/shoot.sh once")
    pics = tmp_path / "pics"
    pics.mkdir()
    photos(pics, int(os.environ.get("CHF_UPLOAD_PHOTOS", "325")), float(os.environ.get("CHF_UPLOAD_MB", "1")))
    data = tmp_path / "data"
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    subprocess.run([sys.executable, str(ROOT / "tools" / "demo_db.py"), str(data), "--fake", "--lat", "33.30", "--lon",
                    "-108.45", "--tz", "America/Denver"], env=env, check=True, capture_output=True)
    lib = data / "storage" / "photos"
    lib.mkdir(parents=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env.update(DATA_DIR=str(data), MODELS_DIR=str(tmp_path / "models"), PHOTO_SOURCE=f"local:{lib}",
               THUMB_WARMUP="false", WEATHER_ENABLED="false", LAT="33.30", LON="-108.45", TZ="America/Denver",
               PUBLIC_URL="https://forecast.example.com", API_TOKEN=TOKEN, HOME=str(tmp_path),
               RCLONE_CONFIG=str(tmp_path / "none.conf"))
    log = open(tmp_path / "server.log", "wb")
    srv = subprocess.Popen([sys.executable, "-m", "chforecast.cli", "serve", "--host", "127.0.0.1", "--port", str(port)],
                           env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(120):
            try:
                urllib.request.urlopen(base + "/api/v1/health", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        r = subprocess.run(["node", str(ROOT / "tools" / "screenshots" / "upload_big.cjs"), base, TOKEN, str(pics)],
                           env={**os.environ, "NODE_PATH": str(tools / "node_modules"),
                                "PLAYWRIGHT_BROWSERS_PATH": str(tools / "browsers")},
                           capture_output=True, text=True, timeout=1200)
        print(r.stdout)
        assert r.returncode == 0 and "Big upload OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:] + \
            (tmp_path / "server.log").read_text(errors="replace")[-3000:]
    finally:
        srv.terminate()
        srv.wait(timeout=30)
        log.close()
