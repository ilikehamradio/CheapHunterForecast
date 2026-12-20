"""ALLOWED_ORIGINS: CORS on /api/v1 only, off by default."""
from fastapi.testclient import TestClient

from chforecast.api import create_app

APP = "https://app.example.com"
PRE = {"Origin": APP, "Access-Control-Request-Method": "GET",
       "Access-Control-Request-Headers": "authorization"}


def test_cors_off_by_default(service):
    c = TestClient(create_app(service))
    r = c.get("/api/v1/health", headers={"Origin": APP})
    assert "access-control-allow-origin" not in r.headers
    assert "access-control-allow-origin" not in c.options("/api/v1/forecast", headers=PRE).headers


def test_cors_for_allowed_origins_on_the_api_only(service):
    service.settings.allowed_origins = APP + "/, https://other.example.com"
    c = TestClient(create_app(service))
    r = c.options("/api/v1/forecast", headers=PRE)
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == APP
    assert "authorization" in r.headers["access-control-allow-headers"].lower()
    r = c.get("/api/v1/whoami", headers={"Origin": APP, "Authorization": "Bearer test-token"})
    assert r.json() == {"role": "admin"} and r.headers["access-control-allow-origin"] == APP
    assert "access-control-allow-credentials" not in r.headers
    # the token is still required
    assert c.get("/api/v1/whoami", headers={"Origin": APP}).status_code == 401
    # other origins, and the web app's own routes, get nothing
    assert "access-control-allow-origin" not in c.get("/api/v1/health", headers={"Origin": "https://evil.example"}).headers
    assert "access-control-allow-origin" not in c.get("/web/api/season", headers={"Origin": APP}).headers
    assert "access-control-allow-origin" not in c.options("/web/api/season", headers=PRE).headers
