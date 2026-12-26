"""The new pages under /next/ (nextui.py): the CheapHunter app served from this server's own origin.

Static files only, with a strict CSP; same sign-in rules as everything else (the owner's cookie, a share key in a
header limited by access.SHARE_ROUTES); unsafe names refused; works with the pages missing (an older build) and on a
server that isn't set up yet. The shared client's routes (CheapHunter src/lib/chf/client.ts CLIENT_ROUTES) are
checked here too, so a rename on either side fails a test."""
import pytest
from fastapi.testclient import TestClient

from chforecast import access, nextui
from chforecast.api import create_app
from tests.conftest import api_routes

ADMIN = {"X-API-Token": "test-token"}
INDEX = '<!doctype html><html><head><script type="module" src="/next/assets/index-abc123.js"></script></head><body><div id="app"></div></body></html>'


@pytest.fixture
def ui(tmp_path, monkeypatch):
    d = tmp_path / "webui"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(INDEX)
    (d / "assets" / "index-abc123.js").write_text("console.log('shell')")
    (d / "assets" / "index-abc123.css").write_text("body{}")
    (d / "assets" / "notes.exe").write_text("x")
    (d / "third-party-licenses.txt").write_text("MIT ...")
    (tmp_path / "secret.txt").write_text("not for you")
    monkeypatch.setenv("CHF_UI_DIR", str(d))
    return d


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def csp(r):
    return r.headers.get("content-security-policy", "")


def test_index_and_deep_links_serve_the_app_with_a_strict_policy(client, ui):
    for path in ("/next/", "/next/forecast", "/next/forecast/season?view=recent", "/next/patterns", "/next/account"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.text == INDEX
        assert r.headers["cache-control"] == "no-cache"
        p = csp(r)
        for part in ("default-src 'self'", "script-src 'self'", "connect-src 'self'", "frame-ancestors 'none'",
                     "object-src 'none'", "base-uri 'none'", "worker-src 'none'"):
            assert part in p, (path, part)
        assert "unsafe-eval" not in p and "script-src 'self' 'unsafe-inline'" not in p
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["x-content-type-options"] == "nosniff"


def test_next_without_slash_goes_to_the_folder(client, ui):
    r = client.get("/next", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/next/"


def test_hashed_files_are_kept_a_year_and_typed(client, ui):
    r = client.get("/next/assets/index-abc123.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")
    assert "immutable" in r.headers["cache-control"]
    assert "frame-ancestors 'none'" in csp(r)
    tag = r.headers["etag"]
    again = client.get("/next/assets/index-abc123.js", headers={"If-None-Match": tag})
    assert again.status_code == 304
    assert client.get("/next/assets/index-abc123.css").headers["content-type"].startswith("text/css")
    assert client.get("/next/third-party-licenses.txt").text == "MIT ..."


@pytest.mark.parametrize("path", [
    "/next/assets/.hidden", "/next/assets/notes.exe", "/next/assets/missing-1.js", "/next/missing.js",
    "/next/assets/a%00b.js", "/next/assets/" + "a" * 300 + ".js",
])
def test_unsafe_or_missing_files_are_refused(client, ui, path):
    r = client.get(path)
    assert r.status_code == 404, path
    assert "not for you" not in r.text


def test_traversal_in_a_deep_link_is_only_the_app_page(client, ui):
    # anything that isn't a plain file name under /next/ is a screen address: the app's page, never a file
    for path in ("/next/../secret.txt", "/next/forecast/../../secret.txt", "/next/a/b/c.txt", "/next/assets/..%2Fsecret.txt",
                 "/next/assets/%2e%2e%2fsecret.txt", "/next/..%2Fsecret.txt", "/next/%2e%2e/secret.txt"):
        r = client.get(path)
        assert "not for you" not in r.text, path
        assert r.status_code in (200, 404) and (r.status_code == 404 or r.text == INDEX), path


def test_missing_build_says_so_plainly(client, tmp_path, monkeypatch):
    monkeypatch.setenv("CHF_UI_DIR", str(tmp_path / "nothing-here"))
    r = client.get("/next/")
    assert r.status_code == 404
    assert "aren't in this server version" in r.text and 'href="/"' in r.text
    assert r.headers["cache-control"] == "no-store"
    assert client.get("/next/forecast").status_code == 404
    assert client.get("/next/assets/index-abc123.js").status_code == 404
    assert not nextui.installed()


def test_pages_need_no_sign_in_but_hold_no_data(client, ui):
    # no token, a wrong token, a share key: the same static page; the data routes still say no
    share = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast"]}).json()["token"]
    for h in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer " + share}):
        assert client.get("/next/", headers=h).text == INDEX
    assert client.get("/web/api/season").status_code == 401
    assert client.get("/web/api/admin/settings", headers={"Authorization": "Bearer " + share}).status_code == 403


def test_owner_cookie_signs_the_pages_in_and_never_a_share_key(client, ui):
    r = client.post("/web/api/login", json={"token": "test-token"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    # same origin: the cookie works for the API the pages call
    assert client.get("/api/v1/whoami").json()["role"] == "admin"
    assert client.get("/web/api/season").status_code == 200
    client.post("/web/api/logout")
    assert client.get("/api/v1/whoami").status_code == 401
    share = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast"]}).json()["token"]
    r = client.post("/web/api/login", json={"token": share})
    assert r.status_code == 403 and "set-cookie" not in r.headers


def test_a_guest_key_in_a_header_wins_over_the_owner_cookie(client, ui):
    """The shell sends a guest's share key with no cookies; even if a browser had both, the key decides."""
    assert client.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    share = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast"]}).json()["token"]
    h = {"Authorization": "Bearer " + share}
    assert client.get("/api/v1/whoami", headers=h).json()["role"] == "share"
    assert client.get("/web/api/admin/settings", headers=h).status_code == 403
    assert client.get("/web/api/photos/1", headers=h).status_code == 403   # no photos scope


def test_pages_are_compressed(client, ui, tmp_path):
    (ui / "assets" / "big-1.js").write_text("x" * 5000)
    r = client.get("/next/assets/big-1.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"


def test_unclaimed_server_serves_the_pages_and_keeps_data_closed(settings, source, ui, monkeypatch):
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    settings.api_token = ""
    svc = Service(settings, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    c = TestClient(create_app(svc))
    if svc.firstrun.claimed():
        pytest.skip("this setup starts claimed")
    assert c.get("/next/").text == INDEX
    assert c.get("/next/assets/index-abc123.js").status_code == 200
    st = c.get("/web/api/setup/status").json()
    assert st["claimed"] is False
    assert c.get("/api/v1/forecast").status_code == 503


def test_next_routes_are_public_and_read_nothing():
    routes = {("GET", "/next"), ("GET", "/next/"), ("GET", "/next/assets/{name}"), ("GET", "/next/{path:path}")}
    assert routes <= access.PUBLIC_ROUTES
    assert not routes & set(access.SHARE_ROUTES)


# CheapHunter src/lib/chf/client.ts CLIENT_ROUTES, word for word
CLIENT_ROUTES = [
    "GET /api/v1/health", "GET /api/v1/whoami", "GET /api/v1/forecast", "GET /api/v1/properties",
    "GET /web/api/season", "GET /web/api/setup/status", "POST /web/api/login", "POST /web/api/logout",
]


def test_shared_client_routes_exist_and_are_gated_as_the_client_expects(service):
    have = set(api_routes(create_app(service)))
    for r in CLIENT_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have, r
    # what a share key may call of them (the guest view): whoami, forecast, properties, season; health and the
    # sign-in routes need no token
    share_ok = {("GET", "/api/v1/whoami"), ("GET", "/api/v1/forecast"), ("GET", "/api/v1/properties"), ("GET", "/web/api/season")}
    assert share_ok <= set(access.SHARE_ROUTES)
    public = {("GET", "/api/v1/health"), ("GET", "/web/api/setup/status"), ("POST", "/web/api/login"), ("POST", "/web/api/logout")}
    assert public <= access.PUBLIC_ROUTES


def test_season_answer_has_what_patterns_reads(client):
    s = client.get("/web/api/season", headers=ADMIN).json()
    for k in ("tiles", "summary", "tod", "groups", "names", "first", "last", "cameras", "properties"):
        assert k in s, k
