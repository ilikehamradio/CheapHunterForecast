from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast.api import create_app


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_page_and_static_files_serve_without_data(client):
    r = client.get("/")
    assert r.status_code == 200 and "static/app.js" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/../api.py").status_code == 404
    assert client.get("/static/nope.js").status_code == 404


def test_every_page_credits_open_meteo_with_links(client):
    # CC BY 4.0, and Open-Meteo asks for an attribution link wherever its data is shown (docs/data-sources.md)
    js = client.get("/static/app.js").text
    assert 'href=\\"https://open-meteo.com/\\"' in js and "Weather data by Open-Meteo.com" in js
    assert 'href=\\"https://creativecommons.org/licenses/by/4.0/\\"' in js


def test_general_text_does_not_assume_a_feeder(client):
    # people marks and logged trips are about the camera spot; only the Feeder card itself talks about a feeder
    page, js = client.get("/").text, client.get("/static/app.js").text
    assert "people at the camera (a card pull, a refill, a check)" in page
    assert "People at the camera" in js and "(a card pull, a refill, a check)" in js
    for text in (page, js):
        assert "at the feeder" not in text.lower() and "refills, card pulls" not in text
        assert "refill log" not in text and "logged refill" not in text and "refills you log" not in text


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
    paths = client.get("/api/openapi.json").json()["paths"]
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
    js = client.get("/static/app.js").text
    assert '$("weekgrid").closest(".card").hidden = true' in js and '$("daycard").hidden = true' in js
    assert 'nameOf(animal).toLowerCase().replace(/^any /, "")' in js   # "Not enough animal visits"


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_web_app_scripts_parse():
    """A syntax error in a script leaves a blank page (it happened once while adding the setup wizard)."""
    import subprocess
    from chforecast.web import WEB_DIR
    for f in sorted(WEB_DIR.glob("*.js")):
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f.name}: {r.stderr}"
