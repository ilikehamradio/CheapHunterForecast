"""The forecast UX audit's Low items: plain words on photo captions, Settings rows and API errors, natural sort,
anti-framing headers, fewer needless requests. Made-up data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "chforecast" / "webapp"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def run_node(defs: str, expr: str):
    out = subprocess.run(["node", "-e", defs + "\nconsole.log(JSON.stringify(" + expr + "));"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_f42_today_card_links_to_location_in_plain_words():
    docs = ROOT / "docs" / "howto"
    for n in ("first-look-at-a-new-server.md", "messages-you-may-see.md", "set-the-location-and-time-zone.md"):
        assert "LAT and LON aren't set" not in (docs / n).read_text(), n


# the whole policy, word for word: a change to it is a decision, never a side effect
CSP_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; "
              "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
              "frame-ancestors 'none'")


def test_f40_api_errors_in_plain_words(service):
    from fastapi.testclient import TestClient

    from chforecast.api import create_app
    c = TestClient(create_app(service))
    A = {"X-API-Token": "test-token"}
    r = c.get("/api/v1/forecast", headers=A, params={"days": "x"})
    assert r.status_code == 422 and r.json() == {"detail": "days: should be a whole number"}
    r = c.get("/web/api/photos/abc/thumb", headers=A)
    assert r.status_code == 422 and r.json()["detail"].count("pid:") == 1
    for path in ("/api/v1/visits", "/api/v1/sightings"):
        r = c.get(path, headers=A, params={"from": "2026-13-45"})
        assert r.status_code == 422 and "from: that isn't a date" in r.json()["detail"], path
        assert c.get(path, headers=A, params={"from": "2026-10-01"}).status_code == 200
    r = c.post("/api/v1/refills", headers=A, json={"ts": "2026-02-30T06:00"})
    assert r.status_code == 422 and "that isn't a date" in r.json()["detail"]
    r = c.get("/api/v1/status", headers={"X-API-Token": "not-the-key"})
    assert r.status_code == 401 and r.json()["detail"] == "That key doesn't work here: check you copied all of it"
    assert "token" not in c.get("/api/v1/status").json()["detail"].lower()


def test_f40_share_key_messages_in_words():
    from chforecast import access
    from chforecast.api import words
    assert words(["any", "buck", "doe"]) == "any, buck or doe" and words(["buck"]) == "buck" and words([]) == ""
    with pytest.raises(ValueError, match=r"^unknown scope settings: pick from "):
        access.check_scopes(["settings"])
    src = (ROOT / "src" / "chforecast" / "places.py").read_text() + (ROOT / "src" / "chforecast" / "api.py").read_text()
    assert "camera(s)" not in src and "; have {sorted" not in src
    assert "photo details are for the server owner only" in src


def test_f45_signed_out_page_goes_straight_to_sign_in(service):
    from fastapi.testclient import TestClient

    from chforecast import appsignin
    from chforecast.api import create_app
    c = TestClient(create_app(service))
    assert c.get("/web/api/setup/status").json()["owner"] is False
    assert c.get("/web/api/setup/status", headers={"X-API-Token": "test-token"}).json()["owner"] is True
    # the CheapHunter app's Server settings session counts as the owner too
    c.post("/app-signin", data={"code": service.app_signin.mint()}, follow_redirects=False)
    assert c.cookies.get(appsignin.COOKIE) and c.get("/web/api/setup/status").json()["owner"] is True


def test_f35_every_answer_refuses_framing_and_sniffing(service):
    from fastapi.testclient import TestClient

    from chforecast.api import create_app
    c = TestClient(create_app(service))
    for path, hdr in (("/api/v1/health", {}), ("/api/v1/status", {}), ("/api/v1/status", {"X-API-Token": "test-token"}),
                      ("/static/howto-search.js", {}), ("/nope", {})):
        r = c.get(path, headers=hdr)
        assert r.headers["x-frame-options"] == "DENY", path
        assert r.headers["content-security-policy"] == CSP_POLICY, path
        assert r.headers.get_list("content-security-policy") == [CSP_POLICY], path
        assert r.headers["referrer-policy"] == "no-referrer", path
        assert r.headers["x-content-type-options"] == "nosniff", path
        assert r.headers.get_list("x-content-type-options") == ["nosniff"], path
