"""Web-app admin: settings saved in the database, and connecting photo sources. No provider is ever contacted:
the sign-in test only reads the redirect URL from the local rclone listener, then cancels."""
import shutil
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import admin_web
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
needs_rclone = pytest.mark.skipif(shutil.which("rclone") is None, reason="rclone not installed")


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def visits(service):
    return [tuple(r) for r in service.reader().execute("SELECT start_ts, end_ts FROM visits ORDER BY start_ts")]


def test_settings_override_env_and_apply_live(client, service, source):
    s = service.settings
    r = client.get("/web/api/admin/settings", headers=A).json()
    assert r["values"]["visit_gap_minutes"] == 10 and r["overridden"] == []
    assert client.put("/web/api/admin/settings", headers=A, json={"lat": 33.3}).status_code == 422
    assert client.put("/web/api/admin/settings", headers=A, json={"source": "ftp://x"}).status_code == 422
    assert client.put("/web/api/admin/settings", headers=A, json={"poll_minutes": 0}).status_code == 422

    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    source.add("feeder/b.jpg", datetime(2026, 11, 1, 6, 20))
    service.poll_once()
    service.work_once()
    assert len(visits(service)) == 2
    r = client.put("/web/api/admin/settings", headers=A,
                   json={"visit_gap_minutes": 30, "lat": 33.3, "lon": -108.45, "public_url": "https://f.example/"})
    assert r.status_code == 200, r.text
    assert s.visit_gap_minutes == 30 and s.lat == 33.3 and s.public_url == "https://f.example"
    assert visits(service) == [("2026-11-01T06:00:00", "2026-11-01T06:20:00")]      # regrouped at once
    assert set(r.json()["overridden"]) == {"visit_gap_minutes", "lat", "lon", "public_url"}

    # a restart keeps the web-app values over .env
    from chforecast.config import Settings
    from chforecast.service import Service
    fresh = Settings(data_dir=s.data_dir, source=s.source, tz=s.tz, weather_enabled=False, api_token="test-token")
    assert Service(fresh, detector=None, classifier=None, source=source).settings.visit_gap_minutes == 30

    r = client.delete("/web/api/admin/settings/visit_gap_minutes", headers=A).json()
    assert s.visit_gap_minutes == 10 and "visit_gap_minutes" not in r["overridden"]
    assert len(visits(service)) == 2


def test_share_keys_cannot_reach_admin(client):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    assert client.get("/web/api/admin/settings", headers=h).status_code == 403
    assert client.get("/web/api/admin/sources", headers=h).status_code == 403


def test_local_browse_and_source_test(client, tmp_path, monkeypatch):
    base = tmp_path / "photos"
    (base / "feeder" / "2026-11").mkdir(parents=True)
    (base / "creek").mkdir()
    (base / "feeder" / "2026-11" / "IMG_1.JPG").write_bytes(b"x")
    (base / "creek" / "IMG_2.jpg").write_bytes(b"y")
    monkeypatch.setattr(admin_web, "LOCAL_BASE", base)
    # the router reads LOCAL_BASE at request time through the module
    b = client.get("/web/api/admin/sources/browse", headers=A, params={"remote": "local"}).json()
    assert b == {"path": "", "dirs": ["creek", "feeder"], "jpgs": 0}
    assert client.get("/web/api/admin/sources/browse", headers=A,
                      params={"remote": "local", "path": "../.."}).status_code == 400
    t = client.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{base}"}).json()
    assert t == {"ok": True, "photos": 2, "cameras": {"feeder": 1, "creek": 1}}
    assert client.post("/web/api/admin/sources/test", headers=A,
                       json={"source": "local:/no/such/dir"}).json()["ok"] is False


@needs_rclone
def test_keyed_remote_never_returns_secrets(client, service):
    r = client.post("/web/api/admin/sources/remotes", headers=A,
                    json={"provider": "b2", "name": "bk", "fields": {"account": "acct123", "key": "SECRETKEY987"}})
    assert r.status_code == 200, r.text
    out = client.get("/web/api/admin/sources", headers=A)
    assert {"name": "bk", "type": "b2", "connected": True} in out.json()["remotes"]
    assert "SECRETKEY987" not in out.text
    conf = service.settings.data_dir / "rclone" / "rclone.conf"
    assert oct(conf.stat().st_mode & 0o777) == "0o600"
    assert client.post("/web/api/admin/sources/remotes", headers=A,
                       json={"provider": "b2", "name": "bad name", "fields": {}}).status_code == 400
    assert client.delete("/web/api/admin/sources/remotes/bk", headers=A).status_code == 200
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []


@needs_rclone
def test_oauth_start_gives_provider_url_and_cancel_cleans_up(client):
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "drive", "name": "gd"})
    assert r.status_code == 200, r.text
    url = r.json()["auth_url"]
    assert url.startswith("https://accounts.google.com/") and "drive.readonly" in url
    assert client.get("/web/api/admin/sources", headers=A).json()["pending"] == {"name": "gd", "provider": "drive"}
    bad = client.post("/web/api/admin/sources/oauth/finish", headers=A,
                      json={"url": "http://localhost:53682/?code=abc&state=wrong"})
    assert bad.status_code == 400 and "doesn't belong" in bad.json()["detail"]
    assert client.post("/web/api/admin/sources/oauth/finish", headers=A,
                       json={"url": "https://evil.example/?code=x"}).status_code == 400
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)
    out = client.get("/web/api/admin/sources", headers=A).json()
    assert out["pending"] is None and out["remotes"] == []
