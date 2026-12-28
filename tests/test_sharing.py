"""Share keys: read-only, scoped, never reach settings, pairing, key management or the web app."""
import re
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import access
from tests.conftest import api_routes
from chforecast.api import create_app
from tests.oldschema import drop_columns

ADMIN = {"X-API-Token": "test-token"}

# The only routes a share key may reach, and the scope each needs. Anything not listed must refuse every share
# key, however many scopes it has. Add a route here only if it is read-only and safe to hand out.
SHARE_ROUTES = {
    ("GET", "/api/v1/whoami"): None,           # any valid key
    ("GET", "/api/v1/properties"): None,       # any valid key: only what it can see, no locations
    ("GET", "/api/v1/forecast"): "forecast",
    ("GET", "/api/v1/visits"): "activity",
    ("GET", "/api/v1/sightings"): "activity",
    # the web app's shared view (the owner's page, read-only): only the key's cameras, filtered (web.share_season)
    ("GET", "/web/api/season"): None,
    # opt-in per key, with the owner's acceptance of the photos warning; only photos of the key's own cameras
    ("GET", "/web/api/photos/{pid}/thumb"): "photos",
    ("GET", "/web/api/photos/{pid}"): "photos",
    # a Privileged key only (tests/test_privileged.py): the Gallery, and clean copies of its photos
    ("GET", "/api/v1/gallery"): "gallery", ("GET", "/api/v1/gallery/days"): "gallery",
    ("GET", "/api/v1/gallery/animals"): "gallery",
    ("GET", "/api/v1/gallery/{pid}/thumb"): "gallery", ("GET", "/api/v1/gallery/{pid}/full"): "gallery",
    ("GET", "/api/v1/gallery/{pid}/clean"): "save", ("GET", "/api/v1/gallery/{pid}/original"): "save",
    ("POST", "/api/v1/gallery/zip"): "save",
}
OPEN_ROUTES = {("GET", "/api/v1/health"), ("POST", "/web/api/login"), ("POST", "/web/api/logout"),
               ("GET", "/"), ("GET", "/static/{name}"),
               ("GET", "/old"),      # the older pages when / opens the new ones: the same file as /, no data
               # first-run setup: the page, whether the server has an owner, and the claim (409 once it has one)
               ("GET", "/setup"), ("GET", "/web/api/setup/status"), ("POST", "/web/api/setup/claim"),
               ("GET", "/favicon.ico"),             # the browser tab icon: a plain image, no data
               ("GET", "/howto"), ("GET", "/static/howto/{name}"),   # the How-to help pages: no data
               # the new pages (nextui.py): the app's static files, no data (tests/test_one_ui.py)
               ("GET", "/next"), ("GET", "/next/"), ("GET", "/next/assets/{name}"), ("GET", "/next/{path:path}"),
               ("POST", "/app-signin"),             # the app's one-time code in the body: no token (test_appsignin.py)
               ("POST", "/api/v1/pair/redeem")}     # a pairing code in the body: no token (test_devices.py)


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def add_cameras(service, *cams):
    with service.writer() as c:
        for cam in cams:
            c.execute("INSERT OR IGNORE INTO cameras (camera, name, created_at) VALUES (?, ?, '2026-01-01')",
                      (cam, cam.title()))


def make_key(client, scopes=("forecast",), cameras=None, label="Neighbor", properties=None):
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": label, "scopes": list(scopes),
                                                               "cameras": cameras, "properties": properties})
    assert r.status_code == 201, r.text
    return r.json()


def hdr(key):
    return {"Authorization": "Bearer " + key["token"]}


def test_the_list_here_is_the_servers_allowlist():
    # a route added to access.SHARE_ROUTES must be added here too, on purpose
    assert SHARE_ROUTES == access.SHARE_ROUTES


def test_every_route_refuses_a_share_key_unless_listed(client):
    key = make_key(client, scopes=("forecast", "activity"))
    routes = api_routes(client.app)
    assert set(SHARE_ROUTES) <= set(routes)
    for method, path in routes:
        if (method, path) in OPEN_ROUTES:
            continue
        url = re.sub(r"\{[^}]+\}", "1", path)
        code = client.request(method, url, headers=hdr(key), json={}).status_code
        if (method, path) in SHARE_ROUTES and SHARE_ROUTES[method, path] in (None, "forecast", "activity"):
            assert code not in (401, 403), (method, path, code)
        else:
            assert code == 403, f"{method} {path} let a share key through ({code})"


def test_scopes_limit_what_a_key_reads(client):
    fc_only = make_key(client, scopes=("forecast",))
    assert client.get("/api/v1/forecast", headers=hdr(fc_only)).status_code == 200
    assert client.get("/api/v1/visits", headers=hdr(fc_only)).status_code == 403
    assert client.get("/api/v1/sightings", headers=hdr(fc_only)).status_code == 403
    act_only = make_key(client, scopes=("activity",))
    assert client.get("/api/v1/forecast", headers=hdr(act_only)).status_code == 403
    assert client.get("/api/v1/visits", headers=hdr(act_only)).status_code == 200


def test_whoami_tells_admin_from_share(client, service):
    add_cameras(service, "north")
    assert client.get("/api/v1/whoami").status_code == 401
    assert client.get("/api/v1/whoami", headers=ADMIN).json() == {"role": "admin"}
    key = make_key(client, scopes=("forecast",), cameras=["north"])
    me = client.get("/api/v1/whoami", headers=hdr(key)).json()
    assert me == {"role": "share", "tier": "standard", "key_id": key["key_id"], "label": "Neighbor", "scopes": ["forecast"],
                  "properties": None, "cameras": ["north"]}


def test_share_key_cant_sign_in_to_the_web_app(client):
    key = make_key(client)
    r = client.post("/web/api/login", json={"token": key["token"]})
    assert r.status_code == 403 and "share key" in r.json()["detail"]
    assert "chf_token" not in r.cookies
    # a hand-made cookie doesn't help either
    client.cookies.set("chf_token", key["token"])
    r = client.get("/web/api/season")          # a share route: only the shared view's part of it, as with a header
    assert r.status_code == 200 and "version" not in r.json() and r.json()["people"] == []
    assert client.get("/web/api/pairing").status_code == 403
    assert client.get("/web/api/config").status_code == 403


def test_key_is_shown_once_and_stored_hashed(client, service):
    service.settings.public_url = "https://forecast.example.com"
    key = make_key(client)
    assert key["token"].startswith("chs_") and key["pairing"]["role"] == "share"
    assert key["pairing"]["token"] == key["token"]
    listed = client.get("/api/v1/share-keys", headers=ADMIN).json()
    assert "token" not in listed["keys"][0] and listed["keys"][0]["hint"] == key["token"][-4:]
    assert set(listed["scopes"]) == {"forecast", "activity", "photos"}
    stored = service.reader().execute("SELECT * FROM share_keys").fetchone()
    assert key["token"] not in [str(v) for v in dict(stored).values()]


def test_edit_and_revoke(client, service):
    add_cameras(service, "north")
    key = make_key(client, scopes=("forecast",))
    kid = key["key_id"]
    r = client.patch(f"/api/v1/share-keys/{kid}", headers=ADMIN, json={"scopes": ["forecast", "activity"],
                                                                       "label": "Hunting club"})
    assert r.status_code == 200 and r.json()["scopes"] == ["activity", "forecast"]
    assert client.get("/api/v1/visits", headers=hdr(key)).status_code == 200      # same key, new scope
    r = client.patch(f"/api/v1/share-keys/{kid}", headers=ADMIN, json={"cameras": ["north"]})
    assert r.json()["cameras"] == ["north"] and r.json()["label"] == "Hunting club"
    r = client.patch(f"/api/v1/share-keys/{kid}", headers=ADMIN, json={"cameras": None})
    assert r.json()["cameras"] is None and r.json()["properties"] is None
    r = client.patch(f"/api/v1/share-keys/{kid}", headers=ADMIN, json={"label": "x"})
    assert r.json()["cameras"] is None and r.json()["scopes"] == ["activity", "forecast"]   # left out: unchanged
    assert client.patch(f"/api/v1/share-keys/{kid}", headers=ADMIN, json={"scopes": ["settings"]}).status_code == 422
    assert client.patch("/api/v1/share-keys/999", headers=ADMIN, json={"label": "x"}).status_code == 404
    assert client.delete(f"/api/v1/share-keys/{kid}", headers=ADMIN).status_code == 204
    assert client.get("/api/v1/forecast", headers=hdr(key)).status_code == 401
    assert client.delete(f"/api/v1/share-keys/{kid}", headers=ADMIN).status_code == 404


def test_bad_keys_are_refused(client):
    for body in ({"label": "a", "scopes": []}, {"label": "a", "scopes": ["admin"]}, {"label": "", "scopes": ["forecast"]},
                 {"label": "a", "scopes": ["forecast"], "cameras": []}):
        assert client.post("/api/v1/share-keys", headers=ADMIN, json=body).status_code == 422, body
    assert client.get("/api/v1/forecast", headers={"X-API-Token": "chs_madeup"}).status_code == 401


def test_camera_limit_filters_activity(client, service, source):
    start = datetime(2026, 11, 1)
    for d in range(5):
        source.add(f"north/{d}.jpg", start + timedelta(days=d, hours=6))
        source.add(f"south/{d}.jpg", start + timedelta(days=d, hours=18))
    service.poll_once()
    service.work_once()
    key = make_key(client, scopes=("activity",), cameras=["north"])
    s = client.get("/api/v1/sightings", headers=hdr(key)).json()
    assert s and {x["camera"] for x in s} == {"north"}
    v = client.get("/api/v1/visits", headers=hdr(key)).json()
    assert v and all(x["cameras"] == ["north"] for x in v)
    # asking for a camera the key can't see is refused, not quietly emptied
    assert client.get("/api/v1/sightings", headers=hdr(key), params={"camera": "south"}).status_code == 403
    assert len(client.get("/api/v1/sightings", headers=ADMIN).json()) == 10


def test_last_used_is_recorded(client, service):
    key = make_key(client)
    assert client.get("/api/v1/share-keys", headers=ADMIN).json()["keys"][0]["last_used_at"] is None
    client.get("/api/v1/forecast", headers=hdr(key))
    assert client.get("/api/v1/share-keys", headers=ADMIN).json()["keys"][0]["last_used_at"] is not None


def test_share_key_list_carries_the_activity_notice(client):
    # the web app shows it (informational, nothing enforced) when a key gets the activity scope
    d = client.get("/api/v1/share-keys", headers=ADMIN).json()
    assert d["activity_notice"] == access.ACTIVITY_NOTICE and "state" in d["activity_notice"]
    assert set(d["scopes"]) == {"forecast", "activity", "photos"}
    assert d["photos_disclaimer"] == access.PHOTOS_DISCLAIMER


SHARE_ADMIN_ROUTES = [("GET", "/api/v1/share-keys"), ("POST", "/api/v1/share-keys"),
                      ("PATCH", "/api/v1/share-keys/{id}"), ("POST", "/api/v1/share-keys/{id}/revoke"),
                      ("POST", "/api/v1/share-keys/{id}/restore"), ("POST", "/api/v1/share-keys/{id}/rotate"),
                      ("DELETE", "/api/v1/share-keys/{id}"), ("POST", "/api/v1/share-keys/sharing-note")]


def test_share_key_management_is_admin_only(client):
    # what the app's "Share with someone" screen calls: the admin token only, never a share key or a wrong token
    guest = make_key(client, scopes=("forecast", "activity"), label="Hunting buddy")
    target = make_key(client, label="Neighbor")
    body = {"label": "x", "scopes": ["forecast"]}
    for method, path in SHARE_ADMIN_ROUTES:
        url = path.replace("{id}", str(target["key_id"]))
        for headers, code in (({}, 401), ({"X-API-Token": "wrong-token"}, 401),
                              ({"Authorization": "Bearer chs_madeup"}, 401), (hdr(guest), 403)):
            r = client.request(method, url, headers=headers, json=body)
            assert r.status_code == code, (method, path, headers, r.status_code)
    assert client.get("/api/v1/forecast", headers=hdr(target)).status_code == 200   # nothing above changed it
    assert client.get("/api/v1/share-keys", headers=ADMIN).status_code == 200
    assert client.patch(f"/api/v1/share-keys/{target['key_id']}", headers=ADMIN, json=body).status_code == 200
    assert client.delete(f"/api/v1/share-keys/{target['key_id']}", headers=ADMIN).status_code == 204
    # revoked: refused on the very next request
    assert client.get("/api/v1/forecast", headers=hdr(target)).status_code == 401
    assert client.get("/api/v1/whoami", headers=hdr(target)).status_code == 401


def test_new_key_is_returned_once_and_never_logged_or_listed(client, service, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    key = make_key(client, label="Hunting buddy")
    client.get("/api/v1/forecast", headers=hdr(key))            # used once
    client.patch(f"/api/v1/share-keys/{key['key_id']}", headers=ADMIN, json={"label": "Hunting club"})
    stored_hash = service.reader().execute("SELECT token_hash FROM share_keys").fetchone()[0]
    for r in (client.get("/api/v1/share-keys", headers=ADMIN),
              client.patch(f"/api/v1/share-keys/{key['key_id']}", headers=ADMIN, json={"scopes": ["forecast"]})):
        assert key["token"] not in r.text and stored_hash not in r.text and "token_hash" not in r.text
        assert '"token"' not in r.text and "qr_svg" not in r.text
    assert key["token"] not in caplog.text and "test-token" not in caplog.text


def test_share_admin_routes_list_is_complete(client):
    # a new share-key route must join the 403 matrix above
    have = {(m, p.replace("{key_id}", "{id}")) for m, p in api_routes(client.app) if p.startswith("/api/v1/share-keys")}
    assert have == set(SHARE_ADMIN_ROUTES)


def test_revoke_keeps_the_row_restore_brings_it_back_delete_removes_it(client):
    key = make_key(client, label="Neighbor")
    kid, url = key["key_id"], f"/api/v1/share-keys/{key['key_id']}"
    r = client.post(url + "/revoke", headers=ADMIN)
    assert r.status_code == 200 and r.json()["revoked_at"] and '"token"' not in r.text
    assert client.get("/api/v1/forecast", headers=hdr(key)).status_code == 401      # cut off at once
    listed = client.get("/api/v1/share-keys", headers=ADMIN).json()["keys"]
    assert [(k["key_id"], bool(k["revoked_at"])) for k in listed] == [(kid, True)]   # still listed, grayed
    assert client.post(url + "/rotate", headers=ADMIN).status_code == 409             # restore it first
    r = client.post(url + "/restore", headers=ADMIN)
    assert r.status_code == 200 and r.json()["revoked_at"] is None
    assert client.get("/api/v1/forecast", headers=hdr(key)).status_code == 200      # the same key works again
    assert client.post(url + "/revoke", headers=ADMIN).status_code == 200
    assert client.delete(url, headers=ADMIN).status_code == 204
    assert client.get("/api/v1/share-keys", headers=ADMIN).json()["keys"] == []
    for action in ("revoke", "restore", "rotate"):
        assert client.post(url + "/" + action, headers=ADMIN).status_code == 404


def test_rotate_gives_a_new_key_with_the_same_access_and_the_old_one_stops(client, service, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    add_cameras(service, "north")
    old = make_key(client, scopes=("forecast", "activity"), cameras=["north"], label="Neighbor")
    client.get("/api/v1/forecast", headers=hdr(old))
    r = client.post(f"/api/v1/share-keys/{old['key_id']}/rotate", headers=ADMIN)
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["token"].startswith("chs_") and new["token"] != old["token"] and new["key_id"] == old["key_id"]
    assert (new["label"], new["scopes"], new["cameras"]) == ("Neighbor", ["activity", "forecast"], ["north"])
    assert new["hint"] == new["token"][-4:] and new["last_used_at"] is None and "pairing" in new
    assert client.get("/api/v1/forecast", headers=hdr(old)).status_code == 401
    assert client.get("/api/v1/visits", headers=hdr(new)).status_code == 200
    stored = dict(service.reader().execute("SELECT * FROM share_keys").fetchone())
    assert new["token"] not in [str(v) for v in stored.values()]                   # only its hash is kept
    listed = client.get("/api/v1/share-keys", headers=ADMIN).text
    assert new["token"] not in listed and '"token"' not in listed
    assert new["token"] not in caplog.text and old["token"] not in caplog.text


def test_schema_5_share_keys_get_revoked_at(tmp_path):
    from chforecast import db
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, created_at) "
                    "VALUES ('Neighbor', 'h', 'abcd', '[\"forecast\"]', '2026-01-01')")
        drop_columns(con, "share_keys", "revoked_at")
        con.execute("UPDATE meta SET value = '5' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)
    assert [k["revoked_at"] for k in access.list_keys(con)] == [None]
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
