"""Add another device (devices.py): one-time pairing codes and per-device keys, never the admin key."""
import logging
import math

import pytest
from fastapi.testclient import TestClient

from chforecast import access, appsignin, devices, merge, pairing
from chforecast.api import create_app

ADMIN = {"Authorization": "Bearer test-token"}
REDEEM = "/api/v1/pair/redeem"
TABLET = {"User-Agent": "Mozilla/5.0 (Linux; Android 14; Tablet) AppleWebKit/537.36"}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def new_code(client, headers=ADMIN) -> dict:
    r = client.post("/web/api/pairing/code", headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()


def redeem(client, code, **kw):
    return client.post(REDEEM, json={"code": code, **kw}, headers=TABLET)


def device_key(client) -> str:
    r = redeem(client, new_code(client)["code"])
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_code_format_and_entropy():
    codes = devices.PairCodes()
    c = codes.mint()
    assert len(c) == 14 and c.count("-") == 2 and devices.normalize(c) is not None
    assert all(ch in devices.ALPHABET for ch in c.replace("-", ""))
    assert devices.CODE_LEN * math.log2(len(devices.ALPHABET)) >= 60          # 60 bits
    assert devices.normalize("abcd efgh jkmn") == "ABCDEFGHJKMN"
    assert devices.normalize("oooo-iiii-llll") == "000011111111"              # read like the setup code
    assert devices.normalize("ABCD-EFGH-JKM") is None and devices.normalize("ABCD-EFGH-JKMU") is None
    assert not devices.looks_like_code("test-token") and not devices.looks_like_code("chs_" + "a" * 43)


def test_redeem_once_gives_a_device_key_that_is_the_admin(client, service):
    assert new_code(client)["svg"] is None                                   # no address: the typed code only
    service.settings.public_url = "https://forecast.example.com"
    got = new_code(client)
    assert got["expires_in"] == 600 and got["svg"] and "<svg" in got["svg"]
    r = redeem(client, got["code"].lower().replace("-", " "))                # typed loosely still works
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    tok = r.json()["token"]
    assert tok.startswith("chd_") and len(tok) >= 47 and tok != "test-token" and r.json()["role"] == "admin"
    me = {"Authorization": "Bearer " + tok}
    assert client.get("/api/v1/whoami", headers=me).json()["role"] == "admin"
    assert client.get("/web/api/config", headers=me).status_code == 200
    # replay: the same code never works twice
    assert redeem(client, got["code"]).status_code == 400
    rows = service.reader().execute("SELECT * FROM devices").fetchall()
    assert len(rows) == 1 and rows[0]["label"] == "CheapHunter app on Android"
    assert tok not in str(dict(rows[0])) and rows[0]["token_hash"] != tok     # kept as a hash only


def test_code_expires_and_a_new_code_replaces_the_old(client, service):
    clock = Clock()
    service.pair_codes._clock = clock
    first = new_code(client)["code"]
    second = new_code(client)["code"]
    assert redeem(client, first).status_code == 400                           # replaced
    clock.t += devices.CODE_TTL + 1
    assert redeem(client, second).status_code == 400                          # ran out
    assert client.get("/web/api/devices", headers=ADMIN).json()["code_left"] == 0


def test_only_the_admin_makes_codes_and_sees_devices(client):
    assert client.post("/web/api/pairing/code").status_code == 401
    share = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast"]}).json()
    sk = {"Authorization": "Bearer " + share["token"]}
    for method, path in (("POST", "/web/api/pairing/code"), ("GET", "/web/api/devices"),
                         ("DELETE", "/web/api/devices/1"), ("DELETE", "/web/api/pairing/code")):
        assert client.request(method, path, headers=sk).status_code == 403
    # a share key can't be swapped for anything either
    assert client.post(REDEEM, json={"code": share["token"]}).status_code in (400, 422)


def test_making_codes_is_rate_limited(client):
    for _ in range(devices.MINT_LIMIT[0]):
        new_code(client)
    r = client.post("/web/api/pairing/code", headers=ADMIN)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_wrong_codes_are_limited_and_burn_the_waiting_code(client, service):
    clock = Clock()
    service.pair_codes._clock = clock
    good = new_code(client)["code"]
    for _ in range(devices.FAIL_LIMIT[0]):
        assert redeem(client, "AAAA-AAAA-AAAA").status_code == 400
    r = redeem(client, good)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    clock.t += devices.FAIL_LIMIT[1] + 1
    assert redeem(client, good).status_code == 400                            # burned: make a new one
    assert redeem(client, new_code(client)["code"]).status_code == 200


def test_a_device_never_sees_or_changes_the_admin_key(client):
    me = {"Authorization": "Bearer " + device_key(client)}
    p = client.get("/web/api/pairing", headers=me).json()
    assert p["token"] is None and p["svg"] is None and p["device"] is True and "test-token" not in str(p)
    assert client.post("/web/api/pairing/rotate", headers=me, json={}).status_code == 409
    assert client.get("/web/api/pairing", headers=ADMIN).json()["token"] == "test-token"
    # it may add another device itself (the owner's tablet adding a second phone)
    assert redeem(client, new_code(client, me)["code"]).status_code == 200


def test_removing_a_device_ends_it_and_its_app_sessions(client):
    tok = device_key(client)
    me = {"Authorization": "Bearer " + tok}
    code = client.post("/api/v1/admin/web-signin", headers=me).json()["code"]
    web = TestClient(client.app)
    r = web.post("/app-signin", content="code=" + code, follow_redirects=False,
                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 303 and web.get("/web/api/config").status_code == 200
    listed = client.get("/web/api/devices", headers=me).json()["devices"]
    assert [d["this"] for d in listed] == [True]
    assert set(listed[0]) == {"device_id", "label", "created_at", "last_used_at", "this"}   # no key, no hash
    assert client.delete(f"/web/api/devices/{listed[0]['device_id']}", headers=ADMIN).status_code == 200
    assert client.get("/api/v1/whoami", headers=me).status_code == 401
    assert web.get("/web/api/config").status_code == 401                      # its Server settings session too
    assert client.get("/api/v1/whoami", headers=ADMIN).status_code == 200      # the admin key is untouched


def test_a_new_admin_key_leaves_device_keys_working(client, service):
    me = {"Authorization": "Bearer " + device_key(client)}
    service.settings.api_token = None
    pairing.rotate_token(service.settings)
    assert client.get("/api/v1/whoami", headers=ADMIN).status_code == 401
    assert client.get("/api/v1/whoami", headers=me).status_code == 200


def test_browser_signs_in_with_a_code_and_gets_its_own_key(client, service):
    code = new_code(client)["code"]
    web = TestClient(client.app)
    r = web.post("/web/api/login", json={"token": code}, headers=TABLET)
    assert r.status_code == 200 and r.json() == {"ok": True}
    cookie = r.headers["set-cookie"]
    assert "chf_token=chd_" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "test-token" not in r.text + cookie
    assert web.get("/web/api/config").status_code == 200
    assert web.get("/web/api/pairing").json()["token"] is None
    assert web.get("/web/api/setup/status").json()["owner"] is True
    label = service.reader().execute("SELECT label FROM devices").fetchone()[0]
    assert label == "Browser on Android"
    again = TestClient(client.app).post("/web/api/login", json={"token": code})
    assert again.status_code == 400 and "didn't work" in again.json()["detail"]


def test_codes_and_keys_never_reach_the_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    code = new_code(client)["code"]
    tok = redeem(client, code).json()["token"]
    client.get("/api/v1/whoami", headers={"Authorization": "Bearer " + tok})
    text = caplog.text
    for secret in (code, code.replace("-", ""), tok):
        assert secret not in text


def test_csrf_a_cross_site_form_cant_redeem_or_make_codes(client):
    # a form post from another site sends text/plain or form data, never JSON: refused before anything happens
    r = client.post(REDEEM, content="code=AAAA-AAAA-AAAA", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 422
    # the web app's cookie is SameSite=strict (test_browser_signs_in...), so a code can't be made cross-site either


def test_device_limit(client, service, monkeypatch):
    monkeypatch.setattr(devices, "DEVICE_MAX", 2)
    device_key(client), device_key(client)
    r = redeem(client, new_code(client)["code"])
    assert r.status_code == 409 and "remove one" in r.json()["detail"]


def test_devices_are_never_merged_in():
    assert "devices" in merge.DROPPED


def test_app_signin_sessions_without_a_device_are_unchanged():
    s = appsignin.AppSignin(lambda: "tok", alive=lambda d: False)
    sid = s.exchange(s.mint())
    assert s.valid(sid)                                                       # the admin key's own sessions


def test_principal_keyless():
    assert access.ADMIN_APP.keyless and access.Principal("admin", device=3).keyless
    assert not access.ADMIN.keyless


def test_signing_out_or_disconnecting_removes_the_device(client, service):
    web = TestClient(client.app)
    assert web.post("/web/api/login", json={"token": new_code(client)["code"]}).status_code == 200
    assert web.post("/web/api/logout", json={}).status_code == 200
    me = {"Authorization": "Bearer " + device_key(client)}
    assert client.delete("/api/v1/pair", headers=me).status_code == 204
    assert client.get("/api/v1/whoami", headers=me).status_code == 401
    assert client.delete("/api/v1/pair", headers=ADMIN).status_code == 204        # the admin key: nothing happens
    assert client.get("/api/v1/whoami", headers=ADMIN).status_code == 200
    assert service.reader().execute("SELECT count(*) FROM devices").fetchone()[0] == 0
