"""Every route, every kind of caller: built from the app's own route table, so a route added later without a guard
fails here (deny by default). The server enforces all of it; the web app's shared view (guest.js) only hides
what the server would refuse anyway."""
import re

import pytest
from fastapi.testclient import TestClient

from chforecast import access, forecast
from chforecast.api import create_app
from tests.conftest import api_routes
from tests.test_properties import two_properties

ADMIN = {"X-API-Token": "test-token"}
# routes that answer without any token (login checks the token in its body; claim is 409 once the server has an owner)
NO_TOKEN_OK = access.PUBLIC_ROUTES | {("POST", "/web/api/setup/claim")}
STREAMS = {("GET", "/api/v1/admin/imports/events")}       # server-sent events: never ends for the admin
SHARE_DENIED = "this is a read-only share key"


@pytest.fixture
def world(service, source):
    """Two properties: 1 has cameras north and south, 2 has camera creek. One key of each kind."""
    client = TestClient(create_app(service))
    pid = two_properties(client, service, source)
    forecast.rebuild(service.reader(), service.settings)

    def key(scopes, **limits):
        r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": scopes, **limits})
        assert r.status_code == 201, r.text
        return {"Authorization": "Bearer " + r.json()["token"]}, r.json()["key_id"]

    full, _ = key(["forecast", "activity"])
    fc_only, _ = key(["forecast"])
    one_cam, _ = key(["forecast", "activity"], cameras=["creek"])
    revoked, kid = key(["forecast", "activity"])
    assert client.post(f"/api/v1/share-keys/{kid}/revoke", headers=ADMIN).status_code == 200
    deleted, kid = key(["forecast", "activity"])
    assert client.delete(f"/api/v1/share-keys/{kid}", headers=ADMIN).status_code == 204
    return {"client": client, "pid": pid, "full": full, "fc_only": fc_only, "one_cam": one_cam,
            "revoked": revoked, "deleted": deleted, "wrong": {"Authorization": "Bearer chs_madeUpKey"},
            "wrong_admin": {"X-API-Token": "not-the-token"}, "none": {}}


def url(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


def test_the_allowlist_matches_the_route_table(world):
    routes = set(api_routes(world["client"].app))
    assert set(access.SHARE_ROUTES) <= routes and access.PUBLIC_ROUTES <= routes
    # nothing on the share list may write, or serve a photo
    assert all(m == "GET" and "/photos" not in p and "/web/api" not in p for m, p in access.SHARE_ROUTES)


@pytest.mark.parametrize("who", ["full", "fc_only", "one_cam"])
def test_share_keys_reach_only_their_routes(world, who):
    client, hdr = world["client"], world[who]
    scopes = {"full": {"forecast", "activity"}, "fc_only": {"forecast"}, "one_cam": {"forecast", "activity"}}[who]
    for method, path in api_routes(client.app):
        r = client.request(method, url(path), headers=hdr, json={})
        if (method, path) in access.PUBLIC_ROUTES:
            assert r.status_code < 500, (method, path, r.status_code)
            continue
        if (method, path) in access.SHARE_ROUTES:
            need = access.SHARE_ROUTES[method, path]
            want = 200 if need is None or need in scopes else 403
            assert r.status_code == want, (who, method, path, r.status_code, r.text[:200])
        else:
            assert r.status_code == 403, f"{who}: {method} {path} let a share key through ({r.status_code})"


@pytest.mark.parametrize("who", ["revoked", "deleted", "wrong", "wrong_admin", "none"])
def test_no_valid_token_reaches_nothing(world, who):
    client = world["client"]
    for method, path in api_routes(client.app):
        if (method, path) in NO_TOKEN_OK:
            continue
        r = client.request(method, url(path), headers=world[who], json={})
        assert r.status_code == 401, f"{who}: {method} {path} answered {r.status_code}"


def test_admin_reads_every_route(world):
    client = world["client"]
    for method, path in api_routes(client.app):
        if method != "GET" or (method, path) in STREAMS:
            continue
        r = client.get(url(path), headers=ADMIN)
        assert r.status_code not in (401, 403) or SHARE_DENIED not in r.text, (path, r.status_code)
        assert r.status_code != 401, (path, r.status_code)


def test_the_central_guard_refuses_a_route_with_no_guard_of_its_own(world):
    # a route added later and forgotten: the share key still gets 403, the admin gets through
    client = world["client"]

    @client.app.get("/api/v1/new-thing-nobody-guarded")
    def unguarded():
        return {"secret": "owner data"}

    assert client.get("/api/v1/new-thing-nobody-guarded", headers=world["full"]).status_code == 403
    assert client.get("/api/v1/new-thing-nobody-guarded", headers=ADMIN).status_code == 200


def test_a_camera_limited_key_sees_only_that_camera(world):
    client, hdr, pid = world["client"], world["one_cam"], world["pid"]
    others = ("north", "south", "Main property", "North", "South")
    me = client.get("/api/v1/whoami", headers=hdr).json()
    assert me["cameras"] == ["creek"] and me["properties"] is None
    props = client.get("/api/v1/properties", headers=hdr)
    assert [(p["property_id"], [c["camera"] for c in p["cameras"]]) for p in props.json()] == [(pid, ["creek"])]
    fc = client.get("/api/v1/forecast", headers=hdr)
    assert fc.json()["selection"]["cameras"] == ["creek"] and [p["property_id"] for p in fc.json()["properties"]] == [pid]
    vis = client.get("/api/v1/visits", headers=hdr)
    sig = client.get("/api/v1/sightings", headers=hdr)
    assert vis.json() and all(v["cameras"] == ["creek"] for v in vis.json())
    assert sig.json() and {s["camera"] for s in sig.json()} == {"creek"}
    for r in (props, fc, vis, sig):
        assert not any(o in r.text for o in others), r.url
    # naming another camera or property: refused, with no data
    for path, params in (("forecast", {"cameras": "north"}), ("forecast", {"properties": "1"}),
                         ("forecast", {"cameras": "creek,south"}), ("visits", {"camera": "north"}),
                         ("visits", {"properties": "1"}), ("sightings", {"cameras": "south"}),
                         ("sightings", {"properties": "1"})):
        r = client.get("/api/v1/" + path, headers=hdr, params=params)
        assert r.status_code == 403, (path, params, r.status_code)
        assert "visit_id" not in r.text and "animals" not in r.text and "sighting_id" not in r.text
    # and photos by id, whatever the id: the photo routes are admin-only
    photo = client.get("/api/v1/sightings", headers=ADMIN).json()[0]["sighting_id"]
    for p in (f"/web/api/photos/{photo}", f"/web/api/photos/{photo}/thumb", f"/web/api/photos/{photo}/info"):
        assert client.get(p, headers=hdr).status_code == 403


def test_a_key_whose_cameras_moved_away_sees_nothing(world, service):
    # a key for property 2; its only camera moves to property 1. The key must not fall back to every camera.
    client, pid = world["client"], world["pid"]
    r = client.post("/api/v1/share-keys", headers=ADMIN,
                    json={"label": "Neighbor", "scopes": ["forecast", "activity"], "properties": [pid]})
    hdr = {"Authorization": "Bearer " + r.json()["token"]}
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"property_id": 1}).status_code == 200
    fc = client.get("/api/v1/forecast", headers=hdr).json()
    assert fc["selection"]["cameras"] == [] and not fc["animals"] and not fc["properties"]
    assert client.get("/api/v1/visits", headers=hdr).json() == []
    assert client.get("/api/v1/sightings", headers=hdr).json() == []
    assert client.get("/api/v1/properties", headers=hdr).json() == []


def test_what_the_web_guest_view_calls(world):
    # guest.js: whoami, properties, forecast, and (with Activity) visits and sightings, all with the key in a header
    client, hdr = world["client"], world["full"]
    for path in ("whoami", "properties", "forecast?days=8", "visits?from=2026-11-01T00:00:00&limit=100",
                 "sightings?from=2026-11-01T00:00:00&limit=5000"):
        assert client.get("/api/v1/" + path, headers=hdr).status_code == 200, path
    # what it never gets: the admin pages, photos, status, settings
    for path in ("/web/api/season", "/web/api/config", "/api/v1/status", "/web/api/photos/1/thumb",
                 "/web/api/admin/settings", "/api/v1/share-keys", "/web/api/pairing", "/web/api/teach"):
        assert client.get(path, headers=hdr).status_code == 403, path
    # the web sign-in still never gives a share key the admin cookie
    tok = hdr["Authorization"][7:]
    r = client.post("/web/api/login", json={"token": tok})
    assert r.status_code == 403 and "shared view" in r.json()["detail"] and "chf_token" not in r.cookies


def test_the_guest_page_calls_only_share_routes():
    # guest.js (the web app's shared view): one fetch, to api/v1/ plus a share route, never a photo or admin route
    from chforecast.web import WEB_DIR
    js = (WEB_DIR / "guest.js").read_text()
    assert js.count("fetch(") == 1 and 'fetch("api/v1/" + path' in js and 'credentials: "omit"' in js
    called = set(re.findall(r'\bget\("([a-z]+)', js))
    assert called == {"whoami", "properties", "forecast", "visits", "sightings"}, called
    assert {("GET", "/api/v1/" + c) for c in called} <= set(access.SHARE_ROUTES)
    for bad in ("web/api", "photos/", "thumb", "<img", "share-keys", 'get("status', "admin/", "chf_token"):
        assert bad not in js, bad
    # the state-law notice, word for word, and the regulations note
    assert access.ACTIVITY_NOTICE in js and "check your state’s regulations" in js and "not legal advice" in js


def test_the_guest_page_never_polls():
    # like the app's activity screen: fetched when opened or reloaded, never in the background (no live sightings)
    from chforecast.web import WEB_DIR
    js = (WEB_DIR / "guest.js").read_text()
    assert "setInterval" not in js and "setTimeout" not in js and "EventSource" not in js
