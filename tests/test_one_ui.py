"""The new pages under /next/ (nextui.py): the CheapHunter app served from this server's own origin.

Static files only, with a strict CSP; same sign-in rules as everything else (the owner's cookie, a share key in a
header limited by access.SHARE_ROUTES); unsafe names refused; works with the pages missing (an older build) and on a
server that isn't set up yet. The shared client's routes (CheapHunter src/lib/chf/client.ts CLIENT_ROUTES) are
checked here too, so a rename on either side fails a test."""
import re

import pytest
from fastapi.testclient import TestClient

from chforecast import __version__, access, admin_web, nextui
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


# CheapHunter src/server/admin.ts ADMIN_ROUTES, word for word: the owner's settings screens in the new pages
ADMIN_ROUTES = [
    "GET /web/api/admin/species", "GET /web/api/admin/settings", "PUT /web/api/admin/settings",
    "POST /web/api/admin/recount", "POST /web/api/pairing/code",
    "DELETE /web/api/pairing/code", "GET /web/api/devices", "DELETE /web/api/devices/{device_id}",
]


def test_admin_screen_routes_exist_and_are_owner_only(client, service):
    have = set(api_routes(create_app(service)))
    share = client.post("/api/v1/share-keys", headers=ADMIN,
                        json={"label": "Buddy", "scopes": ["forecast", "activity"]}).json()["token"]
    for r in ADMIN_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have, r
        assert (m, p) not in access.SHARE_ROUTES and (m, p) not in access.PUBLIC_ROUTES, r
        path = p.replace("{device_id}", "1")
        # nobody and a guest key: refused before anything is read or changed
        assert client.request(m, path, json={}).status_code == 401, r
        assert client.request(m, path, json={}, headers={"Authorization": "Bearer " + share}).status_code == 403, r


def test_animals_screen_reads_and_saves_what_the_new_pages_expect(client):
    """Animals in the new pages: the checklist's shape, a save by the owner's cookie, junk refused in plain words."""
    assert client.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    d = client.get("/web/api/admin/species").json()
    for k in ("species", "always_on", "classified", "reclassify_pending", "last_reclassify"):
        assert k in d, k
    assert d["species"] and all({"key", "name", "hint", "on"} <= set(x) for x in d["species"])
    key = d["species"][0]["key"]
    assert client.put("/web/api/admin/settings", json={"species_off": [key]}).status_code == 200
    again = {x["key"]: x["on"] for x in client.get("/web/api/admin/species").json()["species"]}
    assert again[key] is False and sum(not on for on in again.values()) == 1
    assert client.put("/web/api/admin/settings", json={"species_off": []}).status_code == 200
    assert all(x["on"] for x in client.get("/web/api/admin/species").json()["species"])
    for bad in (["Bad Key!"], ["deer"], "bear", [7], ["x" * 40], ["a"] * 65):
        r = client.put("/web/api/admin/settings", json={"species_off": bad})
        assert r.status_code == 422 and isinstance(r.json()["detail"], str), bad
    assert all(x["on"] for x in client.get("/web/api/admin/species").json()["species"])


# CheapHunter src/server/admin.ts ADVANCED_FIELDS: each setting's limits and the ends of its drop-down
ADVANCED = {"poll_minutes": (1, 1440), "visit_gap_minutes": (1, 180), "min_animal_conf": (0.05, 0.95),
            "photo_reads": (0, 16), "thumb_warmup_mb_s": (0, 100)}


def test_advanced_screen_limits_match_the_server(client):
    from chforecast.admin_web import SettingsPatch
    assert client.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    got = client.get("/web/api/admin/settings").json()
    assert {"values", "recount"} <= set(got) and {"pending", "last"} <= set(got["recount"])
    for k in (*ADVANCED, "repeat_filter", "thumb_warmup"):
        assert k in got["values"], k
    for k, (lo, hi) in ADVANCED.items():
        meta = SettingsPatch.model_fields[k].metadata
        assert next(m.ge for m in meta if hasattr(m, "ge")) == lo, k
        assert next(m.le for m in meta if hasattr(m, "le")) == hi, k
        for v in (lo, hi):
            r = client.put("/web/api/admin/settings", json={k: v})
            assert r.status_code == 200 and r.json()["values"][k] == v, (k, v)
        for v in (lo - 1, hi + 1, "abc", None if k != "photo_reads" else -3):
            if v is None:
                continue
            r = client.put("/web/api/admin/settings", json={k: v})
            assert r.status_code == 422 and isinstance(r.json()["detail"], str), (k, v)
        assert client.get("/web/api/admin/settings").json()["values"][k] == hi
    for k in ("repeat_filter", "thumb_warmup"):
        for v in (False, True):
            assert client.put("/web/api/admin/settings", json={k: v}).json()["values"][k] is v
    # a change that recounts says so in the same answer; Recount now does too
    r = client.put("/web/api/admin/settings", json={"min_animal_conf": 0.3}).json()
    assert r["recount"]["pending"] is True
    assert client.post("/web/api/admin/recount", json={}).json()["recount"]["pending"] is True


# CheapHunter src/server/places.ts PLACES_ROUTES, word for word, with the time zone list of Location & time
# (admin.ts) and src/server/access.ts ACCESS_ROUTES: Cameras & properties, Sharing & access, Backup & restore
OWNER_ROUTES = [
    "GET /api/v1/properties", "POST /api/v1/properties", "PATCH /api/v1/properties/{property_id}",
    "DELETE /api/v1/properties/{property_id}", "GET /api/v1/cameras", "PATCH /api/v1/cameras/{camera}",
    "GET /api/v1/refills", "POST /api/v1/refills", "DELETE /api/v1/refills/{refill_id}",
    "GET /web/api/admin/timezones", "GET /web/api/pairing", "POST /web/api/pairing/rotate",
    "POST /web/api/admin/backup", "POST /web/api/admin/restore",
]


def test_owner_screen_routes_exist_and_a_guest_key_changes_nothing(client, service):
    have = set(api_routes(create_app(service)))
    share = {"Authorization": "Bearer " + client.post(
        "/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]}).json()["token"]}
    for r in OWNER_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have, r
        assert (m, p) not in access.PUBLIC_ROUTES, r
        path = re.sub(r"\{\w+\}", "1", p)
        assert client.request(m, path, json={}).status_code == 401, r
        if (m, p) in access.SHARE_ROUTES:      # a guest may read the property list, nothing more
            assert r == "GET /api/v1/properties", r
        else:
            assert client.request(m, path, json={}, headers=share).status_code == 403, r


def test_the_access_key_is_only_for_the_owner_signed_in_with_it(client, service):
    """Sharing & access: Show answers the key to the owner's own session only, and never caches it."""
    assert client.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    d = client.get("/web/api/pairing").json()
    assert d["token"] == "test-token" and "rotate_blocked" in d
    # a restore without the confirm header, or with junk, changes nothing and says why in plain words
    r = client.post("/web/api/admin/restore", content=b"junk")
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)
    r = client.post("/web/api/admin/restore", content=b"junk", headers={"X-Restore-Confirm": "replace-everything"})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)
    assert client.get("/web/api/pairing").json()["token"] == "test-token"
    # a backup password that is too short is refused before a file is made
    r = client.post("/web/api/admin/backup", json={"password": "short"})
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)


def test_health_says_which_app_build_the_new_pages_are(client, ui):
    assert client.get("/api/v1/health").json()["ui_build"] is None          # a build that didn't say
    for junk in ("", "not a commit", "../../etc/passwd", "zz" * 20, "abc", "a" * 41, "<script>"):
        (ui / ".app-commit").write_text(junk)
        assert client.get("/api/v1/health").json()["ui_build"] is None, junk
    (ui / ".app-commit").write_text("0123456789ABCDEF0123456789abcdef01234567\n")
    assert client.get("/api/v1/health").json() == {"ok": True, "version": __version__, "api_version": 1,
                                                    "ui_build": "0123456789ab", "run": admin_web.RUN}
    (ui / "index.html").unlink()                                             # no pages: no build to name
    assert client.get("/api/v1/health").json()["ui_build"] is None


# CheapHunter src/server/models.ts, sync.ts, teach.ts, merge.ts and places.ts (the feeder), word for word
MORE_OWNER_ROUTES = [
    "GET /web/api/admin/models", "POST /web/api/admin/models/download", "POST /web/api/admin/models/cancel",
    "POST /web/api/admin/models/check", "GET /web/api/admin/photos/check", "POST /web/api/admin/photos/check",
    "POST /web/api/admin/photos/check/cancel", "POST /web/api/admin/photos/sync",
    "GET /web/api/teach", "GET /web/api/teach/next", "GET /web/api/teach/crop/{det_id}", "POST /web/api/teach/label",
    "DELETE /web/api/teach/label/{det_id}", "POST /web/api/teach/train", "POST /web/api/teach/revert",
    "GET /web/api/admin/merge", "POST /web/api/admin/merge/check", "POST /web/api/admin/merge/apply",
    "DELETE /web/api/admin/merge", "GET /api/v1/feeder", "PUT /api/v1/feeder", "PUT /api/v1/admin/update-check",
    "GET /web/api/config",
]


def test_more_owner_screen_routes_exist_and_are_owner_only(client, service):
    have = set(api_routes(create_app(service)))
    share = {"Authorization": "Bearer " + client.post(
        "/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]}).json()["token"]}
    for r in MORE_OWNER_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have, r
        assert (m, p) not in access.SHARE_ROUTES and (m, p) not in access.PUBLIC_ROUTES, r
        path = re.sub(r"\{\w+\}", "1", p)
        assert client.request(m, path, json={}).status_code == 401, r
        assert client.request(m, path, json={}, headers=share).status_code == 403, r


def test_camera_facing_and_the_feeder_as_the_new_pages_send_them(client):
    """Cameras in the new pages: facing and width from lists, a pasted location, cleared with nulls; junk refused."""
    assert client.post("/web/api/login", json={"token": "test-token"}).status_code == 200
    cams = client.get("/api/v1/cameras").json()
    if cams:
        cam = cams[0]["camera"]
        r = client.patch(f"/api/v1/cameras/{cam}", json={"lat": 33.30012, "lon": -108.45021, "facing": 135, "fov": 50})
        assert r.status_code == 200 and (r.json()["facing"], r.json()["fov"]) == (135, 50)
        r = client.patch(f"/api/v1/cameras/{cam}", json={"lat": None, "lon": None, "facing": None, "fov": None})
        assert r.status_code == 200 and r.json()["facing"] is None and r.json()["lat"] is None
        for bad in ({"facing": 400}, {"fov": 0}, {"facing": "north"}, {"lat": 95, "lon": 0}):
            assert client.patch(f"/api/v1/cameras/{cam}", json=bad).status_code == 422, bad
    f = client.get("/api/v1/feeder?property=1").json()
    for k in ("enabled", "since", "times", "seconds"):
        assert k in f, k
    r = client.put("/api/v1/feeder?property=1", json={"enabled": True, "since": None, "times": ["06:30", "17:00"], "seconds": None})
    assert r.status_code == 200 and r.json()["times"] == ["06:30", "17:00"]
    for bad in ({"enabled": True, "seconds": 601}, {"enabled": True, "since": "last week"}, {"enabled": True, "times": ["x"] * 13}):
        assert client.put("/api/v1/feeder?property=1", json=bad).status_code == 422, bad
    assert client.put("/api/v1/feeder?property=1", json={"enabled": False}).status_code == 200


# CheapHunter src/server/photos.ts PHOTO_ROUTES, setup.ts SETUP_ROUTES and species.ts SPECIES_ROUTES, word for word:
# Photos settings, first-run setup and the species model with its re-check, in the new pages
LAST_OWNER_ROUTES = [
    "DELETE /web/api/admin/sftp/password",
    "DELETE /web/api/admin/sources/remotes/{name}",
    "GET /api/v1/recheck",
    "GET /api/v1/recheck/changes",
    "GET /api/v1/recheck/estimate",
    "GET /web/api/admin/folders",
    "GET /web/api/admin/models",
    "GET /web/api/admin/sources",
    "GET /web/api/admin/sources/browse",
    "GET /web/api/admin/sources/plain-warning",
    "GET /web/api/admin/species",
    "GET /web/api/admin/storage",
    "GET /web/api/pairing",
    "GET /web/api/setup/check-url",
    "GET /web/api/setup/info",
    "GET /web/api/setup/status",
    "GET /web/api/teach/crop/{det_id}",
    "PATCH /api/v1/properties/{property_id}",
    "POST /api/v1/recheck/notice/dismiss",
    "POST /api/v1/recheck/pause",
    "POST /api/v1/recheck/resume",
    "POST /api/v1/recheck/undo",
    "POST /web/api/admin/folders",
    "POST /web/api/admin/models/classifier",
    "POST /web/api/admin/models/relabel",
    "POST /web/api/admin/sdcard/forget",
    "POST /web/api/admin/sftp/keys",
    "POST /web/api/admin/sftp/keys/remove",
    "POST /web/api/admin/sftp/password",
    "POST /web/api/admin/sources/oauth/cancel",
    "POST /web/api/admin/sources/oauth/finish",
    "POST /web/api/admin/sources/oauth/start",
    "POST /web/api/admin/sources/remotes",
    "POST /web/api/admin/sources/sftp/hostkey",
    "POST /web/api/admin/sources/sharelink",
    "POST /web/api/admin/sources/sharelink/check",
    "POST /web/api/admin/sources/test",
    "POST /web/api/admin/sources/use",
    "POST /web/api/admin/storages",
    "POST /web/api/admin/storages/{sid}/default",
    "POST /web/api/admin/storages/{sid}/remove",
    "POST /web/api/admin/storages/{sid}/start",
    "POST /web/api/admin/storages/{sid}/stop",
    "POST /web/api/admin/storage/use-library",
    "POST /web/api/setup/claim",
    "POST /web/api/setup/finish",
    "PUT /web/api/admin/sdcard",
    "PUT /web/api/admin/settings",
    "PUT /web/api/admin/sftp",
]
SETUP_OPEN = {("GET", "/web/api/setup/status"), ("POST", "/web/api/setup/claim")}     # before there is an owner


def test_last_owner_screen_routes_exist_and_are_owner_only(client, service):
    have = set(api_routes(create_app(service)))
    share = {"Authorization": "Bearer " + client.post(
        "/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]}).json()["token"]}
    for r in LAST_OWNER_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have, r
        if (m, p) in SETUP_OPEN:                 # answered without a key: the next test says what they give away
            continue
        assert (m, p) not in access.SHARE_ROUTES and (m, p) not in access.PUBLIC_ROUTES, r
        path = re.sub(r"\{\w+\}", "1", p)
        assert client.request(m, path, json={}).status_code == 401, r
        assert client.request(m, path, json={}, headers=share).status_code == 403, r


def test_setup_status_says_nothing_but_whether_there_is_an_owner(client):
    """What the new setup screen reads before anyone is signed in: no address, key, location or photo count."""
    st = client.get("/web/api/setup/status").json()
    assert st["claimed"] is True and set(st) <= {"claimed", "signed_in", "owner", "finished"}
    assert client.get("/web/api/setup/info").status_code == 401
    assert client.post("/web/api/setup/claim", json={}).status_code == 409


# CheapHunter src/server/camtools.ts CAMTOOLS_ROUTES, tidy.ts TIDY_ROUTES and what photos.ts PHOTO_ROUTES gained
# for changing a connection, accepting a share link again and the note on Folders, and activity.ts JOB_ROUTES
GAP_OWNER_ROUTES = [
    "POST /web/api/admin/photos/check/cancel",
    "POST /web/api/thumbs/warmup/cancel",
    "DELETE /api/v1/objects/cleared/{batch}",
    "DELETE /api/v1/objects/{object_id}",
    "GET /api/v1/camera-views",
    "GET /api/v1/objects",
    "GET /api/v1/status",
    "GET /web/api/admin/copies",
    "GET /web/api/admin/sources/remotes/{name}",
    "GET /web/api/admin/storages/{sid}/tidy",
    "POST /api/v1/objects/camera/{camera}/moved",
    "POST /api/v1/objects/offer",
    "POST /api/v1/objects/{object_id}/clear",
    "POST /api/v1/status/fixes-to-check/seen",
    "POST /api/v1/status/odd-times/seen",
    "POST /web/api/admin/copies/delete",
    "POST /web/api/admin/sources/sharelink/accept",
    "POST /web/api/admin/sources/sharelink/change",
    "POST /web/api/admin/storages/note/seen",
    "POST /web/api/admin/storages/{sid}/tidy/dismiss",
    "POST /web/api/admin/storages/{sid}/tidy/resume",
    "POST /web/api/admin/storages/{sid}/tidy/scan",
    "POST /web/api/admin/storages/{sid}/tidy/start",
    "POST /web/api/admin/storages/{sid}/tidy/stop",
    "PUT /api/v1/cameras/{camera}/view",
    "PUT /web/api/admin/sources/remotes/{name}",
]
# a photo and its small picture: the only routes of these screens a guest's key may reach, and only with the opt-in
# photos scope (rule 7)
GAP_PHOTO_ROUTES = ["GET /web/api/photos/{pid}", "GET /web/api/photos/{pid}/thumb"]
# CheapHunter src/server/howto.ts HOWTO_ROUTES: the server's own how-to file and pictures (no data, no key)
HOWTO_ROUTES = ["GET /static/{name}", "GET /static/howto/{name}"]


def test_gap_screen_routes_exist_and_are_owner_only(client, service):
    have = set(api_routes(create_app(service)))
    share = {"Authorization": "Bearer " + client.post(
        "/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]}).json()["token"]}
    for r in GAP_OWNER_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have, r
        assert (m, p) not in access.SHARE_ROUTES and (m, p) not in access.PUBLIC_ROUTES, r
        path = re.sub(r"\{\w+\}", "1", p)
        assert client.request(m, path, json={}).status_code == 401, r
        assert client.request(m, path, json={}, headers=share).status_code == 403, r
    for r in GAP_PHOTO_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have and access.SHARE_ROUTES[(m, p)] == "photos", r
        path = re.sub(r"\{\w+\}", "1", p)
        assert client.request(m, path).status_code == 401, r
        assert client.request(m, path, headers=share).status_code == 403, r      # a key without the photos scope
    for r in HOWTO_ROUTES:
        m, p = r.split(" ", 1)
        assert (m, p) in have and (m, p) in access.PUBLIC_ROUTES, r


def test_the_how_to_file_the_new_pages_read_is_there_with_its_pictures(client):
    d = client.get("/static/howto.json").json()
    assert len(d["howtos"]) > 20 and {"slug", "title", "summary", "section", "html"} <= set(d["howtos"][0])
    slugs = {h["slug"] for h in d["howtos"]}
    assert {"update-the-server", "keep-your-photos-when-you-update"} <= slugs      # linked from Status and Photos
    name = next(iter(d["images"]))
    assert client.get(f"/static/howto/{name}").status_code == 200


OLD_PAGE = "static/app.js"       # only the older pages load it


def test_the_address_opens_the_older_pages_until_the_owner_turns_the_new_ones_on(client, service, ui):
    assert service.settings.new_pages is False
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 200 and OLD_PAGE in r.text
    # only the owner can flip it; a guest's key and nobody can't
    share = {"Authorization": "Bearer " + client.post(
        "/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast"]}).json()["token"]}
    assert client.put("/web/api/admin/settings", json={"new_pages": True}).status_code == 401
    assert client.put("/web/api/admin/settings", json={"new_pages": True}, headers=share).status_code == 403
    assert service.settings.new_pages is False
    for junk in ("maybe", 7, [], {"on": True}):
        assert client.put("/web/api/admin/settings", json={"new_pages": junk}, headers=ADMIN).status_code == 422, junk
    assert client.put("/web/api/admin/settings", json={"new_pages": None}, headers=ADMIN).status_code == 422
    assert service.settings.new_pages is False
    r = client.put("/web/api/admin/settings", json={"new_pages": True}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["values"]["new_pages"] is True
    for path, to in (("/", "/next/"), ("/?view=recent&x=1", "/next/?view=recent&x=1")):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == to and r.headers["cache-control"] == "no-store"
    r = client.get("/howto", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/next/howto"
    # the one way back: the older pages at /old, whatever the switch says; their files and data routes don't move
    r = client.get("/old", follow_redirects=False)
    assert r.status_code == 200 and OLD_PAGE in r.text
    assert r.headers["x-frame-options"] == "DENY" and "script-src 'self'" in csp(r)
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/v1/status", headers=ADMIN).status_code == 200
    assert client.get("/api/v1/status").status_code == 401                # the switch opens no data
    # off again, with Reset too
    assert client.delete("/web/api/admin/settings/new_pages", headers=ADMIN).status_code == 200
    assert service.settings.new_pages is False
    assert OLD_PAGE in client.get("/", follow_redirects=False).text


def test_the_switch_never_sends_anyone_to_pages_this_build_does_not_have(client, service, tmp_path, monkeypatch):
    monkeypatch.setenv("CHF_UI_DIR", str(tmp_path / "nothing-here"))
    assert client.put("/web/api/admin/settings", json={"new_pages": True}, headers=ADMIN).status_code == 200
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 200 and OLD_PAGE in r.text
    for link in ("/setup", "/setup?code=ABC-DEF-GHJ"):
        r = client.get(link, follow_redirects=False)
        assert r.status_code == 200 and "static/setup.js" in r.text


def test_new_pages_can_start_on_from_the_environment(monkeypatch):
    from chforecast.config import Settings
    monkeypatch.delenv("NEW_PAGES", raising=False)
    assert Settings.from_env().new_pages is False
    monkeypatch.setenv("NEW_PAGES", "true")
    assert Settings.from_env().new_pages is True
    monkeypatch.setenv("NEW_PAGES", "banana")
    assert Settings.from_env().new_pages is False


SETUP_LINKS = ("/setup", "/setup?code=ABC-DEF-GHJ")          # without and with the code


def older_setup(r) -> bool:
    return r.status_code == 200 and "static/setup.js" in r.text and OLD_PAGE in r.text


@pytest.mark.parametrize("link", SETUP_LINKS)
def test_the_setup_link_follows_the_switch_and_keeps_its_code(client, service, ui, link):
    """The older pages are the main ones until the owner says otherwise, setup included (a claimed server here)."""
    assert older_setup(client.get(link, follow_redirects=False))
    service.settings.new_pages = True
    r = client.get(link, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/next" + link
    assert r.headers["cache-control"] == "no-store"
    assert client.get(r.headers["location"]).text == INDEX
    service.settings.new_pages = False
    assert older_setup(client.get(link, follow_redirects=False))


@pytest.mark.parametrize("on", [False, True])
def test_both_setups_keep_their_own_address_whatever_the_switch_says(client, service, ui, on):
    service.settings.new_pages = on
    for q in ("", "code=ABC-DEF-GHJ"):
        assert older_setup(client.get("/setup?old=1" + ("&" + q if q else ""), follow_redirects=False))
        r = client.get("/next/setup" + ("?" + q if q else ""), follow_redirects=False)
        assert r.status_code == 200 and r.text == INDEX


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("built", [False, True])
@pytest.mark.parametrize("query", ["", "?code=ABC-DEF-GHJ"])
def test_a_new_server_opens_the_setup_the_switch_picks(settings, source, ui, tmp_path, monkeypatch, on, built, query):
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    settings.api_token = ""
    settings.new_pages = on
    if not built:
        monkeypatch.setenv("CHF_UI_DIR", str(tmp_path / "nothing-here"))
    svc = Service(settings, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    c = TestClient(create_app(svc))
    assert not svc.firstrun.claimed()
    r = c.get("/" + query, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/setup" + query
    r = c.get(r.headers["location"], follow_redirects=False)
    if on and built:
        assert r.status_code == 307 and r.headers["location"] == "/next/setup" + query
        assert c.get(r.headers["location"]).text == INDEX
    else:
        assert older_setup(r)
    if built:                                                              # the new pages open their own setup
        assert c.get("/next/" + query, follow_redirects=False).text == INDEX
        assert c.get("/next/setup" + query, follow_redirects=False).text == INDEX
    assert c.get("/old", follow_redirects=False).status_code == 503        # nothing but setup until there's an owner
    assert c.get("/api/v1/status").status_code == 503


def test_the_job_a_running_line_offers_to_cancel_is_one_the_new_pages_know():
    from chforecast import photocheck, warmup
    assert {"POST /" + photocheck.CANCEL, "POST /" + warmup.CANCEL} <= set(GAP_OWNER_ROUTES)


def test_the_older_pages_link_to_the_new_ones_only_when_this_build_has_them(client, ui, tmp_path, monkeypatch):
    from chforecast import web
    assert client.get("/web/api/config", headers=ADMIN).json()["new_pages"] is True
    monkeypatch.setenv("CHF_UI_DIR", str(tmp_path / "nothing-here"))
    assert client.get("/web/api/config", headers=ADMIN).json()["new_pages"] is False
    app_js = (web.WEB_DIR / "app.js").read_text()
    assert 'CFG.new_pages && !$("newpages")' in app_js and 'f[0] !== "new_pages" || CFG && CFG.new_pages' in app_js


def test_the_older_pages_list_the_switch_too():
    from chforecast import web
    app_js = (web.WEB_DIR / "app.js").read_text()
    assert '["new_pages", "Open the new pages first", "bool",' in app_js and 'new_pages: "det"' in app_js
