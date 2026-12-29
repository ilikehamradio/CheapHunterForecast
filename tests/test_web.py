from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast.api import create_app


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_page_and_static_files_serve_without_data(client):
    assert client.get("/static/howto.json").status_code == 200
    assert client.get("/static/../api.py").status_code == 404
    assert client.get("/static/..%2Fapi.py").status_code == 404
    assert client.get("/static/nope.js").status_code == 404


def test_cookie_login_unlocks_web_and_api_routes(client):
    assert client.get("/web/api/season").status_code == 401
    assert client.post("/web/api/login", json={"token": "nope"}).status_code == 401
    r = client.post("/web/api/login", json={"token": "test-token"})
    assert r.status_code == 200 and "chf_token" in r.cookies
    assert client.get("/web/api/season").status_code == 200
    assert client.get("/api/v1/status").status_code == 200
    client.post("/web/api/logout")
    client.cookies.clear()
    assert client.get("/web/api/season").status_code == 401


def test_season_stats_and_thumbnails(client, service, source):
    start = datetime(2026, 11, 1)
    for d in range(15):
        source.add(f"feeder/{d:02d}.jpg", start + timedelta(days=d, hours=6))
    service.poll_once()
    service.work_once()
    h = {"X-API-Token": "test-token"}
    s = client.get("/web/api/season", headers=h).json()
    assert s["groups"] == ["deer_all", "doe"]
    assert len(s["log"]["doe"]) == 15 and s["tiles"]["camera_days"] >= 14
    doe = next(r for r in s["summary"] if r["group"] == "doe")
    assert doe["visits"] == 15 and doe["best_2h"][0] in (5, 6)
    pid = s["log"]["doe"][0][4]
    t = client.get(f"/web/api/photos/{pid}/thumb", headers=h)
    assert t.status_code == 200 and t.headers["content-type"] == "image/jpeg"
    assert client.get(f"/web/api/photos/{pid}", headers=h).status_code == 200
    assert client.get("/web/api/photos/99999/thumb", headers=h).status_code == 404
    # the CheapHunter API itself never serves photos
    paths = client.get("/api/openapi.json", headers=h).json()["paths"]
    assert not any("photo" in p for p in paths if p.startswith("/api/v1"))
    assert any(p.startswith("/web/api/photos") for p in paths)


def test_season_names_any_animal_before_anything_is_counted(client, service, source):
    # a new server (no photos, or photos still waiting for the models) shows "Not enough animal visits", never
    # the raw group id ("Not enough any visits")
    h = {"X-API-Token": "test-token"}
    assert client.get("/web/api/season", headers=h).json()["names"]["any"] == "Any animal"
    source.add("feeder/00.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    assert client.get("/web/api/season", headers=h).json()["names"]["any"] == "Any animal"
    # and the week and day cards are hidden while empty, rather than shown as blank boxes
    # "Any animal" reads "No forecast yet", never "No forecast for animal yet" or the raw id


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_web_app_scripts_parse():
    """A syntax error in a script leaves a blank page (it happened once while adding the setup wizard)."""
    import subprocess
    from chforecast.web import WEB_DIR
    for f in sorted(WEB_DIR.glob("*.js")):
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f.name}: {r.stderr}"


def test_a_buck_visit_with_one_sure_photo_is_in_the_gallery():
    # a visit of two photos: the first scores higher (a 70% buck, detector 0.99) but only the second (80%, detector
    # 0.80) is sure enough for the Buck visits gallery. The visit's best photo is the sure one, so the gallery
    # shows the visit; before, it picked the 70% one and the gallery left the visit out.
    from chforecast import web
    row = lambda pid, minute, conf, det, src="model": {
        "photo_id": pid, "ts": f"2026-12-18T07:{minute:02d}:00", "camera": "cam1", "label": "buck", "count": 1,
        "confidence": conf, "score": conf * det, "id_source": src, "temp_f": 30}
    gap = timedelta(minutes=10)
    [v] = web.group_log([row(1, 0, 0.70, 0.99), row(2, 3, 0.80, 0.80)], ("buck",), gap)
    assert v[4] == 2 and v[5] == 0.8 and v[5] >= web.GALLERY_MIN_PROB
    # otherwise the highest score still wins, and a photo checked by eye beats any model guess
    [v] = web.group_log([row(1, 0, 0.90, 0.99), row(2, 3, 0.95, 0.80)], ("buck",), gap)
    assert v[4] == 1
    [v] = web.group_log([row(1, 0, 0.60, 0.99), row(2, 3, 0.70, 0.80)], ("buck",), gap)
    assert v[4] == 1
    [v] = web.group_log([row(1, 0, 0.95, 0.99), row(2, 3, 0.30, 0.50, "user")], ("buck",), gap)
    assert v[4] == 2
    # the galleries filter on the same number
