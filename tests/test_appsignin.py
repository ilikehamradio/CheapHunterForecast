"""The CheapHunter app's Server settings screen: one-time sign-in codes (appsignin.py), never the admin token."""
import hashlib
import logging

import pytest
from fastapi.testclient import TestClient

from chforecast import appsignin
from chforecast.api import create_app

ADMIN = {"Authorization": "Bearer test-token"}
MINT = "/api/v1/admin/web-signin"


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def mint(client) -> str:
    r = client.post(MINT, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["expires_in"] == 60 and r.json()["path"] == "/app-signin"
    return r.json()["code"]


def sign_in(client, code):
    return client.post("/app-signin", content="code=" + code, follow_redirects=False,
                       headers={"Content-Type": "application/x-www-form-urlencoded"})


def share_key(client) -> dict:
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast"]})
    return {"Authorization": "Bearer " + r.json()["token"]}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_code_signs_in_once_and_redirects_to_a_clean_address(client, service):
    code = mint(client)
    assert len(code) >= 43                                  # 32 random bytes, url-safe
    r = sign_in(client, code)
    assert r.status_code == 303
    assert r.headers["location"] == "./#settings"           # no code, no token in the address
    assert code not in r.headers["location"] and "token" not in r.headers["location"]
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(appsignin.COOKIE + "=") and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "Max-Age=3600" in cookie and code not in cookie and "test-token" not in cookie
    # the session works for the web app (Settings and the API it uses) ...
    assert client.get("/web/api/config").status_code == 200
    assert client.get("/api/v1/status").status_code == 200
    # ... and the code works only once
    client.cookies.clear()
    again = sign_in(client, code)
    assert again.status_code == 400 and "expired" in again.text and appsignin.COOKIE not in again.headers.get("set-cookie", "")
    assert client.get("/web/api/config").status_code == 401


def test_wrong_or_missing_code(client):
    mint(client)
    for body in ("code=nope", "", "code=", "code=" + "x" * 5000):
        r = client.post("/app-signin", content=body, follow_redirects=False,
                        headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert r.status_code == 400 and "set-cookie" not in r.headers


def test_app_session_never_sees_or_changes_the_token(client):
    sign_in(client, mint(client))
    p = client.get("/web/api/pairing").json()
    assert p["token"] is None and p["svg"] is None and p["in_app"] is True
    assert client.get("/web/api/config").json()["in_app"] is True        # no "Connect your phone" button in the app
    assert "test-token" not in client.get("/web/api/pairing").text
    r = client.post("/web/api/pairing/rotate", json={})
    assert r.status_code == 409
    # a browser signed in with the token still sees it
    client.cookies.clear()
    assert client.get("/web/api/pairing", headers=ADMIN).json()["token"] == "test-token"
    assert client.get("/web/api/config", headers=ADMIN).json()["in_app"] is False


def test_app_session_cant_mint_and_isnt_a_header_token(client):
    r = sign_in(client, mint(client))
    sid = r.cookies[appsignin.COOKIE]
    assert client.post(MINT).status_code == 403                       # the cookie alone can't make more codes
    client.cookies.clear()
    assert client.get("/api/v1/status", headers={"Authorization": "Bearer " + sid}).status_code == 401
    assert client.get("/api/v1/status", headers={"X-API-Token": sid}).status_code == 401


def test_web_cookie_cant_mint(client):
    assert client.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    assert client.post(MINT).status_code == 403                       # header only, not the browser's cookie


def test_share_key_is_refused(client, service):
    key = share_key(client)
    for method in ("POST", "DELETE"):
        r = client.request(method, MINT, headers=key)
        assert r.status_code == 403 and "read-only share key" in r.text
    assert service.app_signin.counts() == (0, 0)
    assert client.post(MINT).status_code == 401


def test_a_new_code_replaces_the_old_one(client):
    old = mint(client)
    new = mint(client)
    assert sign_in(client, old).status_code == 400
    assert sign_in(client, new).status_code == 303


def test_minting_is_rate_limited(client):
    n, _ = appsignin.MINT_LIMIT
    for _ in range(n):
        mint(client)
    r = client.post(MINT, headers=ADMIN)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_signing_out_ends_the_session(client):
    sign_in(client, mint(client))
    assert client.post("/web/api/logout", json={}).status_code == 200
    assert client.get("/web/api/config").status_code == 401


def test_the_app_ends_every_session_and_code(client, service):
    sid = sign_in(client, mint(client)).cookies[appsignin.COOKIE]
    code = mint(client)
    r = client.delete(MINT, headers=ADMIN)
    assert r.status_code == 200 and r.json() == {"ended": 1}
    assert service.app_signin.counts() == (0, 0)
    assert sign_in(client, code).status_code == 400
    client.cookies.set(appsignin.COOKIE, sid)
    assert client.get("/web/api/config").status_code == 401


def test_code_expires_after_a_minute():
    clock = Clock()
    a = appsignin.AppSignin(lambda: "tok", clock)
    code = a.mint()
    clock.t += appsignin.CODE_TTL - 1
    assert a.exchange(code)
    code = a.mint()
    clock.t += appsignin.CODE_TTL
    assert a.exchange(code) is None


def test_session_expires_and_ends_with_a_new_token():
    clock, tok = Clock(), ["tok"]
    a = appsignin.AppSignin(lambda: tok[0], clock)
    sid = a.exchange(a.mint())
    assert a.valid(sid)
    clock.t += appsignin.SESSION_TTL
    assert not a.valid(sid)
    clock.t += appsignin.MINT_LIMIT[1]
    sid = a.exchange(a.mint())
    tok[0] = "a new token"
    assert not a.valid(sid)
    tok[0] = "tok"
    assert not a.valid(sid)                 # gone for good, even if the old token came back


def test_only_hashes_are_kept():
    a = appsignin.AppSignin(lambda: "tok", Clock())
    code = a.mint()
    held = repr(vars(a))
    assert code not in held and hashlib.sha256(code.encode()).hexdigest() in held
    sid = a.exchange(a.mint())
    held = repr(vars(a))
    assert sid not in held and hashlib.sha256(sid.encode()).hexdigest() in held and "'tok'" not in held


def test_codes_and_sessions_are_never_logged(client, caplog):
    caplog.set_level(logging.DEBUG)
    code = mint(client)
    r = sign_in(client, code)
    sid = r.cookies[appsignin.COOKIE]
    client.get("/web/api/config")
    sign_in(client, code)                   # a used code: still nothing logged
    client.delete(MINT, headers=ADMIN)
    for secret in (code, sid, "test-token"):
        assert secret not in caplog.text
        for rec in caplog.records:
            assert secret not in str(rec.args) and secret not in rec.getMessage()


@pytest.mark.parametrize("section,where", [("location", "./#settings/location"), ("", "./#settings"),
                                           ("../evil", "./#settings"), ("a" * 40, "./#settings"),
                                           ("Location", "./#settings"), ("x%23y", "./#settings")])
def test_the_app_can_open_one_settings_section(client, section, where):
    """The app's "Set the location" opens Settings → Location & time; anything but a plain word opens the start."""
    r = client.post("/app-signin", content="code=" + mint(client) + "&section=" + section, follow_redirects=False,
                    headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 303 and r.headers["location"] == where
