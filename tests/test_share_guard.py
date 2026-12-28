"""Every route, every kind of caller: built from the app's own route table, so a route added later without a guard
fails here (deny by default). The server enforces all of it; the web app's shared view (guest.js) only hides
what the server would refuse anyway."""
import io
from datetime import datetime
import json
import re

import pytest
from PIL import Image
from fastapi.testclient import TestClient

from chforecast import access, forecast
from chforecast.api import create_app
from tests.conftest import api_routes
from tests.test_properties import two_properties
from tests.oldschema import drop_columns

ADMIN = {"X-API-Token": "test-token"}
# routes that answer without any token (login checks the token in its body; claim is 409 once the server has an owner)
NO_TOKEN_OK = access.PUBLIC_ROUTES | {("POST", "/web/api/setup/claim")}
STREAMS = {("GET", "/api/v1/admin/imports/events")}       # server-sent events: never ends for the admin
SHARE_DENIED = "this is a read-only share key"
ACK = {"accept": True, "version": access.PHOTOS_DISCLAIMER_VERSION}
PHOTOS = ["forecast", "activity", "photos"]


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


@pytest.fixture
def world(service, source):
    """Two properties: 1 has cameras north and south, 2 has camera creek. One key of each kind."""
    client = TestClient(create_app(service))
    pid = two_properties(client, service, source)
    forecast.rebuild(service.reader(), service.settings)

    def key(scopes, **limits):
        extra = {"photos_ack": ACK} if "photos" in scopes else {}
        r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": scopes, **limits, **extra})
        assert r.status_code == 201, r.text
        return {"Authorization": "Bearer " + r.json()["token"]}, r.json()["key_id"]

    full, _ = key(["forecast", "activity"])
    fc_only, _ = key(["forecast"])
    act_only, _ = key(["activity"])
    one_cam, _ = key(["forecast", "activity"], cameras=["creek"])
    photos, _ = key(PHOTOS)
    one_cam_photos, _ = key(PHOTOS, cameras=["creek"])
    sig = client.get("/api/v1/sightings", headers=ADMIN).json()
    creek = next(x["photo_id"] for x in sig if x["camera"] == "creek")
    north = next(x["photo_id"] for x in sig if x["camera"] == "north")
    revoked, kid = key(["forecast", "activity"])
    assert client.post(f"/api/v1/share-keys/{kid}/revoke", headers=ADMIN).status_code == 200
    deleted, kid = key(["forecast", "activity"])
    assert client.delete(f"/api/v1/share-keys/{kid}", headers=ADMIN).status_code == 204
    return {"client": client, "pid": pid, "full": full, "fc_only": fc_only, "act_only": act_only, "one_cam": one_cam, "photos": photos,
            "one_cam_photos": one_cam_photos, "creek_photo": creek, "north_photo": north,
            "revoked": revoked, "deleted": deleted, "wrong": {"Authorization": "Bearer chs_madeUpKey"},
            "wrong_admin": {"X-API-Token": "not-the-token"}, "none": {}}


def url(path: str, photo: int = 1) -> str:
    # the photo routes get a photo every photos key may see (camera creek); the rest, 1
    return re.sub(r"\{[^}]+\}", str(photo) if "/photos/" in path else "1", path)


def test_the_allowlist_matches_the_route_table(world):
    routes = set(api_routes(world["client"].app))
    assert set(access.SHARE_ROUTES) <= routes and access.PUBLIC_ROUTES <= routes
    # nothing on the share list may write (the zip's POST only carries a list of ids); the photo routes on it are the two
    # image routes, behind "photos", and the Gallery's, behind scopes only a Privileged key can have
    assert {k for k in access.SHARE_ROUTES if k[0] != "GET"} == {("POST", "/api/v1/gallery/zip")}
    # under /web/api: the season statistics for the shared view (filtered: web.share_season) and the two image routes
    assert {k for k in access.SHARE_ROUTES if "/web/api" in k[1]} == {k for k in access.PHOTO_ROUTES if "/web/api" in k[1]} \
        | {("GET", "/web/api/season")}
    assert {access.SHARE_ROUTES[k] for k in access.SHARE_ROUTES if "gallery" in k[1]} == {"gallery", "save"}
    assert not {"gallery", "save"} & access.SCOPES.keys()
    photo = {k for k in access.SHARE_ROUTES if "/photos" in k[1]}
    assert photo == {k for k in access.PHOTO_ROUTES if "gallery" not in k[1]} == {("GET", "/web/api/photos/{pid}/thumb"), ("GET", "/web/api/photos/{pid}")}
    assert all(access.SHARE_ROUTES[k] == "photos" for k in photo)
    assert ("GET", "/web/api/photos/{pid}/info") not in access.SHARE_ROUTES      # file paths: admin only


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam", "photos", "one_cam_photos"])
def test_share_keys_reach_only_their_routes(world, who):
    client, hdr = world["client"], world[who]
    scopes = {"full": {"forecast", "activity"}, "fc_only": {"forecast"}, "act_only": {"activity"},
              "one_cam": {"forecast", "activity"},
              "photos": set(PHOTOS), "one_cam_photos": set(PHOTOS)}[who]
    for method, path in api_routes(client.app):
        r = client.request(method, url(path, world["creek_photo"]), headers=hdr, json={})
        if (method, path) in access.PUBLIC_ROUTES:
            assert r.status_code < 500, (method, path, r.status_code)
            continue
        if (method, path) in access.SHARE_ROUTES:
            need = access.SHARE_ROUTES[method, path]
            want = 200 if need is None or need in scopes else 403
            assert r.status_code == want, (who, method, path, r.status_code, r.text[:200])
            if need == "photos":
                assert (r.headers["content-type"] == "image/jpeg") == (want == 200), (who, path)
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
    # and photos by id, whatever the id: without the photos scope, never, not even its own camera's
    for photo in (world["creek_photo"], world["north_photo"], 999999):
        for p in (f"/web/api/photos/{photo}", f"/web/api/photos/{photo}/thumb", f"/web/api/photos/{photo}/info"):
            r = client.get(p, headers=hdr)
            assert r.status_code == 403 and r.headers["content-type"] == "application/json"
    assert all("photo_id" not in x for x in sig.json()) and all("photo_id" not in x for x in vis.json())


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
    # the shared view (app.js guest mode, through guest.js): whoami, the season statistics, the forecast, all with
    # the key in a header
    client, hdr = world["client"], world["full"]
    for path in ("/api/v1/whoami", "/web/api/season", "/api/v1/forecast?days=8"):
        assert client.get(path, headers=hdr).status_code == 200, path
    # what it never gets: the admin pages, status, settings, photos without the Photos permission
    for path in ("/web/api/config", "/api/v1/status", "/web/api/photos/1/thumb", "/web/api/photos/1",
                 "/web/api/admin/settings", "/api/v1/share-keys", "/web/api/pairing", "/web/api/teach",
                 "/api/v1/cameras", "/api/v1/refills", "/api/v1/feeder"):
        assert client.get(path, headers=hdr).status_code == 403, path
    # the web sign-in still never gives a share key the admin cookie
    tok = hdr["Authorization"][7:]
    r = client.post("/web/api/login", json={"token": tok})
    assert r.status_code == 403 and "shared view" in r.json()["detail"] and "chf_token" not in r.cookies


# ---------------------------------------------------------------------------------------------- /web/api/season
SECRET_NOTE, SECRET_PLACE = "gate code 4321 under the rock", "Uncle's back forty"
ADMIN_ONLY_KEYS = {"note", "lat", "lon", "facing", "fov", "range_m", "view", "views", "default", "clock", "offset_hours", "version", "own_location", "path"}


def keys_in(v) -> set:
    if isinstance(v, dict):
        return set(v) | set().union(*(keys_in(x) for x in v.values()))
    if isinstance(v, list):
        return set().union(*(keys_in(x) for x in v)) if v else set()
    return set()


def secrets_out(client, service, world):
    """Notes, locations and names a share key must never see; and a vehicle on one of creek's best photos."""
    pid = world["pid"]
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"note": SECRET_NOTE, "lat": 33.123456,
                                                                       "facing": 137, "fov": 52,
                                                                       "lon": -108.654321}).status_code == 200
    assert client.patch("/api/v1/cameras/north", headers=ADMIN, json={"note": SECRET_NOTE}).status_code == 200
    assert client.patch(f"/api/v1/properties/{pid}", headers=ADMIN, json={"name": "River farm", "note": SECRET_NOTE,
                                                                          "lat": 33.123456, "lon": -108.654321}).status_code == 200
    assert client.patch("/api/v1/properties/1", headers=ADMIN, json={"name": SECRET_PLACE}).status_code == 200
    full = client.get("/web/api/season", headers=ADMIN).json()
    held = next(v[4] for v in full["log"]["deer_all"] if v[3] == "creek")
    with service.writer() as w:
        w.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) VALUES (?, 'vehicle', 0.9, .1, .1, .2, .2)",
                  (held,))
    return held


def season(client, hdr, **params):
    r = client.get("/web/api/season", headers=hdr, params=params)
    assert r.status_code == 200, r.text
    return r.json(), r.text


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam", "photos", "one_cam_photos"])
def test_the_shared_season_has_nothing_admin_only(world, service, who):
    client, hdr = world["client"], world[who]
    held = secrets_out(client, service, world)
    me = client.get("/api/v1/whoami", headers=hdr).json()
    s, text = season(client, hdr)
    assert not (keys_in(s) & ADMIN_ONLY_KEYS), keys_in(s) & ADMIN_ONLY_KEYS
    for bad in (SECRET_NOTE, "33.12", "108.65", "test-token", hdr["Authorization"][7:], ".jpg", "chs_", "zero-shot",
                "manual", "label_head"):
        assert bad not in text, (who, bad)
    assert s["people"] == [] and s["properties_without_location"] == []          # never people at the camera
    cams = {c["camera"] for c in s["cameras"]}
    want = {"creek"} if me["cameras"] == ["creek"] else {"north", "south", "creek"}
    assert cams == want and set(s["selection"]["cameras"]) == want
    if want == {"creek"}:
        assert [p["name"] for p in s["properties"]] == ["River farm"] and SECRET_PLACE not in text
        assert "north" not in text and "south" not in text
    log_ids = {v[4] for vs in s["log"].values() for v in vs}
    if "activity" not in me["scopes"]:
        assert s["log"] == {} and s["summary"] == [] and s["tod"] == {} and s["first"] is None and s["last"] is None
        assert s["tiles"] == {} and "bucks_does" not in s
        today = datetime.now(service.settings.zone).date().isoformat()
        assert s["days"] and min(s["days"]) >= today and all(d[0] == 0 for d in s["days"].values())
    else:
        assert s["log"] and s["summary"] and s["first"]
        assert {v[6] for vs in s["log"].values() for v in vs} <= {"checked", "model"}
        assert {v[3] for vs in s["log"].values() for v in vs} <= {",".join(sorted(want))} | want | {"north,south"}
    if "photos" not in me["scopes"]:
        assert log_ids <= {None}
    else:
        ids = log_ids - {None}
        assert ids and held not in log_ids                      # a vehicle on it: held back, the visit stays as text
        photo_cam = dict(service.reader().execute("SELECT photo_id, camera FROM photos").fetchall())
        assert {photo_cam[i] for i in ids} <= want
        for i in ids:                                          # every id it's given, it may open
            assert client.get(f"/web/api/photos/{i}/thumb", headers=hdr).status_code == 200
        assert client.get(f"/web/api/photos/{held}/thumb", headers=hdr).status_code == 403


def test_the_shared_season_refuses_other_cameras(world):
    client, hdr = world["client"], world["one_cam"]
    for params in ({"cameras": "north"}, {"properties": "1"}, {"cameras": "creek,south"}, {"cameras": "no-such-cam"},
                   {"properties": "99"}):
        r = client.get("/web/api/season", headers=hdr, params=params)
        assert r.status_code == 403, (params, r.status_code)
        assert "log" not in r.text and "north" not in r.text.replace(params.get("cameras", ""), "")
    # its own camera or property, by name: fine
    assert season(client, hdr, cameras="creek")[0]["selection"]["cameras"] == ["creek"]
    assert season(client, hdr, properties=str(world["pid"]))[0]["selection"]["cameras"] == ["creek"]
    # the admin still learns that an id doesn't exist
    assert client.get("/web/api/season", headers=ADMIN, params={"cameras": "no-such-cam"}).status_code == 404


def test_the_shared_season_doesnt_change_the_admins(world, service):
    # the season is cached for every caller: what a share key gets is built afresh, never edited in place
    client = world["client"]
    before = client.get("/web/api/season", headers=ADMIN).json()
    for who in ("full", "fc_only", "photos", "one_cam"):
        season(client, world[who])
    after = client.get("/web/api/season", headers=ADMIN).json()
    assert after == before and before["version"] and any(c.get("clock") for c in before["cameras"])


def test_a_moved_away_key_gets_no_season(world):
    # no cameras is not every camera (both would be the cache key '')
    client, pid = world["client"], world["pid"]
    r = client.post("/api/v1/share-keys", headers=ADMIN,
                    json={"label": "Neighbor", "scopes": ["forecast", "activity"], "properties": [pid]})
    hdr = {"Authorization": "Bearer " + r.json()["token"]}
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"property_id": 1}).status_code == 200
    s, text = season(client, hdr)
    assert s["cameras"] == [] and s["properties"] == [] and s["selection"]["cameras"] == [] and s["log"] == {}
    assert s["week"] == {} and s["feeders"] == {} and "north" not in text


def test_the_guest_page_calls_only_share_routes():
    # The shared view is app.js in guest mode, with guest.js's one fetch (the key in a header, never a cookie or
    # URL). In guest mode, app.js asks only for share routes: season, forecast (with the Forecast scope), and with
    # photos the two image routes, as blobs. guest.js asks only for whoami.
    from chforecast.web import WEB_DIR
    js, app = (WEB_DIR / "guest.js").read_text(), (WEB_DIR / "app.js").read_text()
    assert js.count("fetch(") == 1 and "fetch(url" in js and 'credentials: "omit"' in js
    assert set(re.findall(r'\bget\("([^"]+)"', js)) == {"api/v1/whoami"}
    guest = app[app.index("async function guestReload"):app.index("async function startGuest")]
    called = set(re.findall(r'api\("([^"?]+)', guest))
    assert called == {"web/api/season", "api/v1/forecast"}, called
    assert {("GET", "/" + c) for c in called} <= set(access.SHARE_ROUTES)
    assert 'can("forecast") ? api("api/v1/forecast' in guest
    # every other api() call in app.js is the owner's: guest mode refuses anything but a GET, and its pages that
    # would call them (Settings, Teach, the Cameras table, status) aren't in its DOM
    assert 'if (opts.method && opts.method !== "GET") throw new Error("the shared view is read-only")' in app
    for gone in ('"view-settings", "view-teach"', 'cameras: "places"', 'nav.tabs a[data-view="teach"], nav.tabs a[data-view="settings"]',
                 'if (can("gallery")) guestGallery(); else { drop($("view-gallery"));'):
        assert gone in app
    assert "if (GUEST) return guestReload(q);" in app and 'if (GUEST) { $("banners").innerHTML = GUEST.banners(); return; }' in app
    # photos as blobs through guest.js (never the key in a URL), only behind the photos scope
    assert "createObjectURL" in js and "revokeObjectURL" in js and "?key=" not in js and "?key=" not in app
    assert "const src = im.dataset.gsrc;" in app and "GUEST.blob(src)" in app and "if (GUEST) GUEST.blob(url)" in app
    assert 'photos: "photos"' in app and 'bucks: "activity"' not in app   # buck photos live in Photos, behind the photos scope (U3)
    assert 'if (!$("photos")) return; // a shared view without photos' in app and 'gallery("buck", "Buck visits"' in app
    # uploading photos is the owner's alone: no Upload button in the shared view, and no upload route for a share key
    assert '(GUEST ? "" : \'<div class="ctl"><button class="btn primary" type="button" id="upopen">Upload photos' in app
    assert not any("upload" in path for _, path in access.SHARE_ROUTES)
    for bad in ("/info", "share-keys", "api/v1/status", "admin/", "chf_token", "web/api/config"):
        assert bad not in js and bad not in guest, bad
    # the state-law notices, word for word; the regulations note is on the page itself
    assert access.ACTIVITY_NOTICE in js and access.PHOTOS_NOTICE in js and access.SAVE_NOTICE in js and "not legal advice" in js
    page = (WEB_DIR / "index.html").read_text()
    assert "check your state’s regulations" in page.replace("\n  ", " ")


def test_the_guest_page_never_polls():
    # like the app's activity screen: fetched when opened or reloaded, never in the background (no live sightings).
    # The owner's 60 s status timer is never started in guest mode, and stopped if it was.
    from chforecast.web import WEB_DIR
    js, app = (WEB_DIR / "guest.js").read_text(), (WEB_DIR / "app.js").read_text()
    assert "setInterval" not in js and "setTimeout" not in js and "EventSource" not in js
    guest = app[app.index("async function guestReload"):app.index("// a new server shows the setup wizard")]
    assert "setInterval" not in guest and "setTimeout" not in guest and "clearInterval(timer)" in guest
    # the owner's Add another device code (Settings, admin only): a countdown and a check that the code was used, only
    # while a code shows, stopped when the card goes away
    dev = app[app.index("// Add another device (devices.py)"):app.index("// share keys: read-only keys")]
    assert dev.count("setInterval(") == 2 and dev.count("return stopDevCode()") == 2
    rest = app.replace(dev, "")
    assert rest.count("setInterval(") == 1 and "EventSource" not in app and "WebSocket" not in app
    # the can't-reach-the-server retries (every 30 s while it's down) are the owner's only
    net = app[app.index("function netChange(up) {"):]
    assert net.index('if (GUEST || $("app").hidden) return;') < net.index("setTimeout(")
    # the owner's start() (with the timer) runs only when no share key is remembered
    assert "if (window.chfGuest && window.chfGuest.resume(startGuest" in app


# ---------------------------------------------------------------------------------------------- photos, opt-in
def test_a_photos_key_reaches_only_its_cameras_photos(world, service):
    client, hdr = world["client"], world["one_cam_photos"]
    mine, other = world["creek_photo"], world["north_photo"]
    for p in (f"/web/api/photos/{mine}", f"/web/api/photos/{mine}/thumb"):
        r = client.get(p, headers=hdr)
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
        assert r.headers["cache-control"] == "no-store"          # a revoked key keeps nothing in the browser
    # another camera's photo, a photo that doesn't exist, one still queued, file details: 403 and no data
    queued = service.reader().execute("SELECT max(photo_id) + 1 FROM photos").fetchone()[0]
    for photo in (other, 999999, queued, 0, -1):
        for p in (f"/web/api/photos/{photo}", f"/web/api/photos/{photo}/thumb", f"/web/api/photos/{photo}/info"):
            r = client.get(p, headers=hdr)
            assert r.status_code == 403, (p, r.status_code)
            assert r.headers["content-type"] == "application/json" and b"\xff\xd8" not in r.content
            assert "north" not in r.text and ".jpg" not in r.text
    # the photo ids it's given are all its own camera's
    sig = client.get("/api/v1/sightings", headers=hdr).json()
    vis = client.get("/api/v1/visits", headers=hdr).json()
    assert sig and {s["camera"] for s in sig} == {"creek"} and all(s["photo_id"] for s in sig)
    assert vis and all(v["photo_id"] for v in vis)
    cams = dict(service.reader().execute("SELECT photo_id, camera FROM photos").fetchall())
    assert {cams[s["photo_id"]] for s in sig} | {cams[v["photo_id"]] for v in vis} == {"creek"}
    # a photos key on every camera opens both
    for photo in (mine, other):
        assert client.get(f"/web/api/photos/{photo}/thumb", headers=world["photos"]).status_code == 200


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam"])
def test_a_key_without_photos_gets_no_image_at_all(world, who):
    # the photo viewer's Download is the owner's only; the server refuses a key without photos any image anyway:
    # no image of any camera, in any size, however it's asked for (a download is the same request)
    client, hdr = world["client"], world[who]
    for photo in (world["creek_photo"], world["north_photo"]):
        for p in (f"/web/api/photos/{photo}", f"/web/api/photos/{photo}/thumb", f"/web/api/photos/{photo}?download=1",
                  f"/web/api/photos/{photo}/info", f"/web/api/teach/photo/{photo}", f"/web/api/teach/crop/1"):
            r = client.get(p, headers=hdr)
            assert r.status_code == 403, (who, p, r.status_code)
            assert r.headers["content-type"] == "application/json" and b"\xff\xd8" not in r.content, (who, p)


def test_the_central_guard_checks_the_photo_before_the_route(world, monkeypatch):
    # even if the route's own check were lost, the central guard refuses another camera's photo
    from chforecast import web
    client, hdr = world["client"], world["one_cam_photos"]
    calls = []
    real = web.share_photo
    monkeypatch.setattr(web, "share_photo", lambda *a: (calls.append(a[2]), real(*a))[1])
    assert client.get(f"/web/api/photos/{world['north_photo']}/thumb", headers=hdr).status_code == 403
    assert calls == [str(world["north_photo"])]               # the guard's check, by the raw path value: first


def test_photos_with_a_person_or_vehicle_are_never_shared(client, service, source):
    from datetime import datetime
    source.add("creek/people.jpg", datetime(2026, 11, 3, 7), color=(250, 10, 10))    # FakeDetector: a person
    source.add("creek/deer.jpg", datetime(2026, 11, 4, 7))
    service.poll_once()
    service.work_once()
    c = service.reader()
    person = c.execute("SELECT photo_id FROM photos WHERE path = 'creek/people.jpg'").fetchone()[0]
    deer = c.execute("SELECT photo_id FROM photos WHERE path = 'creek/deer.jpg'").fetchone()[0]
    with service.writer() as w:          # a vehicle, below the person count's own threshold, on the deer photo
        w.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) VALUES (?, 'vehicle', 0.35, .1, .1, .2, .2)",
                  (deer,))
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "B", "scopes": PHOTOS, "photos_ack": ACK})
    hdr = {"Authorization": "Bearer " + r.json()["token"]}
    for photo in (person, deer):
        assert client.get(f"/web/api/photos/{photo}/thumb", headers=hdr).status_code == 403
        assert client.get(f"/web/api/photos/{photo}/thumb", headers=ADMIN).status_code == 200   # the owner sees all
    sig = client.get("/api/v1/sightings", headers=hdr).json()
    assert sig == [] and client.get("/api/v1/visits", headers=hdr).json() == []       # nothing says there are any
    assert {s["photo_id"] for s in client.get("/api/v1/sightings", headers=ADMIN).json()} >= {person, deer}


def gps_jpeg() -> bytes:
    """A camera-like photo: EXIF time, make, model and a GPS position, a comment and an ICC profile."""
    im = Image.new("RGB", (640, 360), (90, 120, 60))
    ex = Image.Exif()
    ex[306] = "2026:11:05 06:30:00"
    ex[271], ex[272] = "ExampleCam", "Trail 9000"
    gps = ex.get_ifd(0x8825)
    gps.update({1: "N", 2: (33.0, 18.0, 0.0), 3: "W", 4: (108.0, 27.0, 0.0)})
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex, icc_profile=b"FAKEICCPROFILE" * 8, comment=b"camera serial 12345")
    return buf.getvalue()


def no_hidden_details(data: bytes):
    im = Image.open(io.BytesIO(data))
    assert im.format == "JPEG"
    assert not im.getexif() and not im.getexif().get_ifd(0x8825)
    assert "exif" not in im.info and "icc_profile" not in im.info and "comment" not in im.info
    for marker in (b"Exif\x00\x00", b"ExampleCam", b"Trail 9000", b"FAKEICC", b"serial 12345", b"2026:11:05"):
        assert marker not in data, marker


def test_shared_photos_carry_no_exif_or_gps(client, service, source):
    raw = gps_jpeg()
    assert Image.open(io.BytesIO(raw)).getexif().get_ifd(0x8825)            # the original has a GPS position
    source.files["creek/gps.jpg"] = raw
    service.poll_once()
    service.work_once()
    pid = service.reader().execute("SELECT photo_id FROM photos WHERE path = 'creek/gps.jpg' AND status = 'done'"
                                   ).fetchone()[0]
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "B", "scopes": PHOTOS, "photos_ack": ACK})
    hdr = {"Authorization": "Bearer " + r.json()["token"]}
    for path in (f"/web/api/photos/{pid}", f"/web/api/photos/{pid}/thumb", f"/web/api/photos/{pid}/thumb"):
        r = client.get(path, headers=hdr)          # the thumbnail twice: made, then from the cache
        assert r.status_code == 200 and r.headers.get("x-chf-photo") != "unavailable", path
        no_hidden_details(r.content)


def forget_acceptance(service):
    with service.writer() as c:
        c.execute("DELETE FROM meta WHERE key = ?", (access.ACK_KEY,))


def share_keys(client):
    return client.get("/api/v1/share-keys", headers=ADMIN).json()


def test_photos_need_the_owners_acceptance(world, service):
    client = world["client"]
    forget_acceptance(service)          # as if never accepted: the world's photo keys have none now
    j = share_keys(client)
    assert j["photos_accepted"] is None and not any("photos" in k["scopes"] for k in j["keys"])
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=world["photos"]).status_code == 403
    base = {"label": "Buddy", "scopes": PHOTOS}
    v = access.PHOTOS_DISCLAIMER_VERSION
    for bad in ({}, {"photos_ack": None}, {"photos_ack": {"accept": False, "version": v}},
                {"photos_ack": {"accept": True, "version": 0}}, {"photos_ack": {"accept": True, "version": v + 1}},
                {"photos_ack": {"accept": True}},
                # consent is a JSON true and a whole-number version: strings and 1 were coerced into a yes before
                {"photos_ack": {"accept": "true", "version": v}}, {"photos_ack": {"accept": 1, "version": v}},
                {"photos_ack": {"accept": "yes", "version": v}}, {"photos_ack": {"accept": True, "version": str(v)}},
                {"photos_ack": {"accept": True, "version": float(v)}}, {"photos_ack": "accept"},
                {"photos_ack": [True, v]}):
        r = client.post("/api/v1/share-keys", headers=ADMIN, json={**base, **bad})
        assert r.status_code == 422, (bad, r.status_code)
        assert client.post("/api/v1/share-keys/sharing-note", headers=ADMIN,
                           json=bad.get("photos_ack") or {}).status_code == 422
    assert share_keys(client)["photos_accepted"] is None
    # photos are of the visits the key sees: they need activity
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "B", "scopes": ["forecast", "photos"],
                                                                "photos_ack": ACK})
    assert r.status_code == 422 and "activity" in r.text
    assert share_keys(client)["photos_accepted"] is None
    # an existing key: turning photos on asks too, and a refusal changes nothing
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Later", "scopes": ["forecast", "activity"]})
    kid, hdr = r.json()["key_id"], {"Authorization": "Bearer " + r.json()["token"]}
    assert r.json()["photos_accepted_at"] is None
    u = f"/api/v1/share-keys/{kid}"
    r = client.patch(u, headers=ADMIN, json={"label": "Renamed", "scopes": PHOTOS})
    assert r.status_code == 422 and "accept" in r.json()["detail"]
    k = next(k for k in share_keys(client)["keys"] if k["key_id"] == kid)
    assert k["label"] == "Later" and "photos" not in k["scopes"]
    # accepted with the change: recorded once for the server, with the version and the time
    r = client.patch(u, headers=ADMIN, json={"scopes": PHOTOS, "photos_ack": ACK})
    assert r.status_code == 200 and "photos" in r.json()["scopes"] and r.json()["photos_accepted_at"]
    acc = share_keys(client)["photos_accepted"]
    assert acc["version"] == v and acc["at"] and acc["by"] == "owner"
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=hdr).status_code == 200
    # the keys that had photos before work again: their photos scope was never dropped
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=world["photos"]).status_code == 200
    # from now on photos are a plain checkbox: off and on again, and on a new key, without asking
    assert client.patch(u, headers=ADMIN, json={"scopes": ["forecast", "activity"]}).json()["photos_accepted_at"] is None
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=hdr).status_code == 403
    assert client.patch(u, headers=ADMIN, json={"scopes": PHOTOS}).status_code == 200
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=hdr).status_code == 200
    r = client.post("/api/v1/share-keys", headers=ADMIN, json=base)
    assert r.status_code == 201 and "photos" in r.json()["scopes"]
    assert share_keys(client)["photos_accepted"] == acc       # accepting again doesn't move the first record
    assert client.post("/api/v1/share-keys/sharing-note", headers=ADMIN, json=ACK).json()["photos_accepted"] == acc
    # new keys still start with photos off: nothing turns them on but the scope
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "New", "scopes": ["forecast"]})
    assert r.json()["scopes"] == ["forecast"]
    # unchecking activity can't leave photos behind
    assert client.patch(u, headers=ADMIN, json={"scopes": ["forecast", "photos"]}).status_code == 422


def test_only_the_owner_accepts_the_photos_note(world, service):
    client = world["client"]
    forget_acceptance(service)
    for who in ("full", "photos", "fc_only", "wrong", "none"):
        r = client.post("/api/v1/share-keys/sharing-note", headers=world[who], json=ACK)
        assert r.status_code in (401, 403), (who, r.status_code)
    assert share_keys(client)["photos_accepted"] is None


def test_an_older_client_accepts_with_the_version_it_showed(world, service):
    """Clients from before the once-per-server note send the 8-point warning's version 1 with each key."""
    client = world["client"]
    forget_acceptance(service)
    r = client.post("/api/v1/share-keys", headers=ADMIN,
                    json={"label": "Old app", "scopes": PHOTOS, "photos_ack": {"accept": True, "version": 1}})
    assert r.status_code == 201 and "photos" in r.json()["scopes"]
    assert share_keys(client)["photos_accepted"]["version"] == 1
    # the GET still has what older clients read: the version, title, points and accept line
    d = share_keys(client)["photos_disclaimer"]
    assert {"version", "title", "points", "accept", "text"} <= d.keys() and d["points"]


def test_a_new_note_version_asks_again(world, service, monkeypatch):
    client = world["client"]
    v = access.PHOTOS_DISCLAIMER_VERSION
    assert share_keys(client)["photos_accepted"]["version"] == v          # the world's keys accepted it
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=world["photos"]).status_code == 200
    monkeypatch.setattr(access, "PHOTOS_DISCLAIMER_VERSION", v + 1)
    monkeypatch.setattr(access, "PHOTOS_ACCEPT_COVERS", (v + 1,))
    j = share_keys(client)
    assert j["photos_accepted"] is None and not any("photos" in k["scopes"] for k in j["keys"])
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=world["photos"]).status_code == 403
    base = {"label": "Buddy", "scopes": PHOTOS}
    assert client.post("/api/v1/share-keys", headers=ADMIN, json=base).status_code == 422
    assert client.post("/api/v1/share-keys", headers=ADMIN, json={**base, "photos_ack": ACK}).status_code == 422
    r = client.post("/api/v1/share-keys/sharing-note", headers=ADMIN, json={"accept": True, "version": v + 1})
    assert r.status_code == 200 and r.json()["photos_accepted"]["version"] == v + 1
    assert client.get(f"/web/api/photos/{world['creek_photo']}/thumb", headers=world["photos"]).status_code == 200
    assert client.post("/api/v1/share-keys", headers=ADMIN, json=base).status_code == 201


def test_an_old_key_has_no_photos(tmp_path):
    from chforecast import db
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, created_at) VALUES "
                    "('Neighbor', ?, 'abcd', '[\"forecast\", \"activity\"]', '2026-01-01')",
                    (access._hash("chs_oldKey"),))
        # a row that says photos but was never accepted (edited by hand, say): still no photos
        con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, created_at) VALUES "
                    "('Edited', ?, 'efgh', '[\"activity\", \"photos\"]', '2026-01-01')", (access._hash("chs_edited"),))
        drop_columns(con, "share_keys", "photos_ack_version", "photos_ack_at")
        con.execute("UPDATE meta SET value = '7' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    assert {"photos_ack_version", "photos_ack_at"} <= {r[1] for r in con.execute("PRAGMA table_info(share_keys)")}
    assert access.photos_ack(con) is None
    for k in access.list_keys(con):
        assert "photos" not in k["scopes"] and k["photos_accepted_at"] is None
    for tok in ("chs_oldKey", "chs_edited"):
        p = access.lookup(con, tok)
        assert p is not None and not p.can("photos")
    con.close()


def test_keys_accepted_one_by_one_keep_their_photos(tmp_path):
    """An older server kept the 8-point warning's acceptance on each key (version 1): it counts as the server's."""
    from chforecast import db
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        for label, tok, scopes, ver, at in (
                ("Buddy", "chs_buddy", '["activity", "photos"]', 1, "2026-01-05T08:00:00"),
                ("Later", "chs_later", '["activity", "photos"]', 1, "2026-02-01T08:00:00"),
                ("Off", "chs_off", '["activity"]', 1, "2025-12-01T08:00:00"),     # photos turned off since
                ("Edited", "chs_edit", '["activity", "photos"]', None, None)):
            con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, created_at, photos_ack_version, "
                        "photos_ack_at) VALUES (?, ?, 'abcd', ?, '2026-01-01', ?, ?)",
                        (label, access._hash(tok), scopes, ver, at))
        con.execute("DELETE FROM meta WHERE key = ?", (access.ACK_KEY,))
        con.execute("UPDATE meta SET value = '15' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)
    assert access.photos_ack(con) == {"version": 1, "at": "2026-01-05T08:00:00", "by": "key"}
    assert access.lookup(con, "chs_buddy").can("photos") and access.lookup(con, "chs_later").can("photos")
    # once accepted, a row that asks for photos gets them: the scope is the owner's checkbox
    assert access.lookup(con, "chs_edit").can("photos") and not access.lookup(con, "chs_off").can("photos")
    con.close()
    con = db.init(path)                 # runs again on every start: the record stays as it was
    assert access.photos_ack(con)["at"] == "2026-01-05T08:00:00"
    con.close()


def test_the_photos_note_says_what_the_owner_takes_on():
    d = access.PHOTOS_DISCLAIMER
    short = d["text"] + " " + d["accept"]
    for words in ("Some states limit", "trail-camera photos", "game sightings", "up to you",
                  "check your state's regulations", "my responsibility"):
        assert words in short, words
    assert len(d["text"]) < 220 and d["text"].count(". ") <= 1           # one or two plain sentences
    more = " ".join(d["points"])
    for words in ("laws", "not legal advice", "GPS", "hidden details", "Revoke", "person or a vehicle",
                  "personal viewing"):
        assert words in more, words
    assert "once for this server" in d["once"] and "start with photos off" in d["once"]
    assert "personal viewing" in access.PHOTOS_NOTICE and "state's laws" in access.PHOTOS_NOTICE
    assert "photos" not in access.SCOPES["activity"].split("(")[0]


def test_the_cli_needs_the_acceptance_too(service, capsys, monkeypatch):
    from chforecast import cli
    service.settings.public_url = ""
    monkeypatch.setattr(cli, "unclaimed_stop", lambda s: None)
    args = type("A", (), {"action": "create", "label": "B", "scope": PHOTOS, "property": None, "camera": None,
                          "accept_photo_warning": False, "tier": "standard", "relation": "", "all_properties": False,
                          "accept_privileged_warning": False})
    with pytest.raises(SystemExit) as e:
        cli.cmd_share(service.settings, args)
    assert "--accept-photo-warning" in str(e.value)
    out = capsys.readouterr().out
    assert access.PHOTOS_DISCLAIMER["text"] in out and access.PHOTOS_DISCLAIMER["points"][1] in out
    args.accept_photo_warning = True
    cli.cmd_share(service.settings, args)
    assert "Photos: on" in capsys.readouterr().out
    # accepted once for the server: the next photos key needs no flag and prints no note
    args.accept_photo_warning = False
    cli.cmd_share(service.settings, args)
    out = capsys.readouterr().out
    assert "Photos: on" in out and access.PHOTOS_DISCLAIMER["text"] not in out


UPLOAD_ROUTES = [("GET", "/api/v1/admin/uploads"), ("POST", "/api/v1/admin/uploads"),
                 ("POST", "/api/v1/admin/uploads/connection"), ("PUT", "/api/v1/admin/uploads/{import_id}/files"),
                 ("POST", "/api/v1/admin/uploads/{import_id}/finish")]


def test_upload_routes_are_never_on_the_share_list(world):
    routes = set(api_routes(world["client"].app))
    assert set(UPLOAD_ROUTES) <= routes
    assert not set(UPLOAD_ROUTES) & (set(access.SHARE_ROUTES) | access.PUBLIC_ROUTES)
    assert not [k for k in [*access.SHARE_ROUTES, *access.PUBLIC_ROUTES] if "upload" in k[1]]


@pytest.mark.parametrize("who", ["full", "fc_only", "one_cam", "photos", "one_cam_photos"])
def test_no_share_key_can_upload(world, service, who):
    # every kind of key, with a real batch open and the warning accepted: 403 before anything is read or written
    client, hdr = world["client"], world[who]
    from chforecast import storage, uploads
    service.settings.source = storage.library_source(service.settings)
    ok = client.post("/api/v1/admin/uploads", headers=ADMIN, json={
        "camera": "creek", "files": 2, "bytes": 10,
        "warning": {"accept": True, "version": uploads.WRITE_WARNING_VERSION}})
    assert ok.status_code == 201, ok.text
    imp = ok.json()["id"]
    body = jpeg_bytes()
    tries = [client.get("/api/v1/admin/uploads", headers=hdr),
             client.post("/api/v1/admin/uploads", headers=hdr, json={"camera": "creek", "files": 1, "bytes": 1}),
             client.post("/api/v1/admin/uploads/connection", headers=hdr, json={"name": ""}),
             client.put(f"/api/v1/admin/uploads/{imp}/files", headers=hdr, params={"name": "a.jpg"}, content=body),
             client.post(f"/api/v1/admin/uploads/{imp}/finish", headers=hdr)]
    for r in tries:
        assert r.status_code == 403 and SHARE_DENIED in r.text, (who, r.request.url, r.status_code)
    assert service.reader().execute("SELECT count(*) FROM photos WHERE path LIKE 'creek/%/a.jpg'").fetchone()[0] == 0
    lib = storage.library_dir(service.settings)
    assert not list(lib.rglob("a.jpg"))
    assert service.hub.get(imp).files_done == 0
    # the owner still can
    r = client.put(f"/api/v1/admin/uploads/{imp}/files", headers=ADMIN, params={"name": "a.jpg"}, content=body)
    assert r.json()["result"] == "added"


def test_the_guest_page_has_no_upload():
    from chforecast.web import WEB_DIR
    js = (WEB_DIR / "guest.js").read_text()
    assert "upload" not in js.lower()


def jpeg_bytes():
    buf, ex = io.BytesIO(), Image.Exif()
    ex[306] = "2026:10:03 06:41:12"                      # (a photo without a date isn't saved)
    Image.new("RGB", (64, 48), (10, 20, 30)).save(buf, "JPEG", exif=ex)
    return buf.getvalue()


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam", "photos", "one_cam_photos"])
def test_share_keys_get_no_app_signin_code(world, service, who):
    """The app's Server settings sign-in (appsignin.py) is admin only: the central guard refuses every share key,
    and the route itself wants the admin token in a header."""
    client = world["client"]
    assert ("POST", "/api/v1/admin/web-signin") not in access.SHARE_ROUTES
    for method in ("POST", "DELETE"):
        r = client.request(method, "/api/v1/admin/web-signin", headers=world[who])
        assert r.status_code == 403 and SHARE_DENIED in r.text, (who, method, r.status_code)
    assert service.app_signin.counts() == (0, 0)


def test_share_keys_never_reach_folders_and_storages(world):
    """Settings → Folders & cameras is the owner's: storage names, folders and the default storage. The sweep above
    covers every route; these are named here so a rename can't drop them from it unnoticed."""
    client = world["client"]
    new = [("GET", "/web/api/admin/folders"), ("POST", "/web/api/admin/folders"), ("POST", "/web/api/admin/storages"),
           ("POST", "/web/api/admin/storages/{sid}/stop"), ("POST", "/web/api/admin/storages/{sid}/start"),
           ("POST", "/web/api/admin/storages/{sid}/default"), ("POST", "/web/api/admin/storages/{sid}/remove"),
           ("POST", "/web/api/admin/storages/note/seen")]
    assert set(new) <= set(api_routes(client.app)) and not set(new) & set(access.SHARE_ROUTES)
    for who in ("full", "photos"):
        for method, path in new:
            r = client.request(method, path.replace("{sid}", "1"), headers=world[who], json={"folders": []})
            assert r.status_code == 403, (who, method, path, r.status_code)
            assert "Folder" not in r.text and "local:" not in r.text


# --------------------------------------------------------------------------- docs pages and outside resources
def test_no_docs_pages_and_the_schema_is_owner_only(world):
    # FastAPI's Swagger UI and ReDoc pages load their scripts and styles from a CDN: they're turned off
    client = world["client"]
    for path in ("/api/docs", "/api/redoc", "/docs", "/redoc", "/api/docs/oauth2-redirect", "/openapi.json"):
        for hdr in (ADMIN, {}):
            assert client.get(path, headers=hdr).status_code == 404, path
    assert client.get("/api/openapi.json").status_code == 401
    assert client.get("/api/openapi.json", headers=world["full"]).status_code == 403
    r = client.get("/api/openapi.json", headers=ADMIN)
    assert r.status_code == 200 and "/api/v1/forecast" in r.json()["paths"]
    assert "/api/openapi.json" not in r.json()["paths"]


# what a page fetches by itself (not a link the owner clicks): scripts, styles, icons, images, frames, fonts
_LOADS = [re.compile(p, re.I) for p in (
    r"<(?:script|img|iframe|source|audio|video|embed)\b[^>]*\bsrc\s*=\s*[\"']?([^\"'\s>]+)",
    r"<link\b[^>]*\bhref\s*=\s*[\"']?([^\"'\s>]+)",
    r"<object\b[^>]*\bdata\s*=\s*[\"']?([^\"'\s>]+)",
    r"url\(\s*[\"']?([^\"')\s]+)",
    r"@import\s+[\"']([^\"']+)",
    r"\b(?:fetch|import|importScripts|EventSource|WebSocket|Worker)\s*\(\s*[\"'`]([^\"'`]+)",
    r"\.src\s*=\s*[\"'`]([^\"'`]+)",
)]
_CDNS = re.compile(r"jsdelivr|unpkg|cdnjs|googleapis|gstatic|tiangolo|bootstrapcdn|jquery\.com|fontawesome",
                   re.I)


def _outside(text: str) -> list[str]:
    found = [m for rx in _LOADS for m in rx.findall(text) if re.match(r"(?i)(https?:|wss?:)?//", m)]
    return found + _CDNS.findall(text)


def test_no_page_loads_anything_from_outside(world):
    """Every page the server serves, and every file under /static, fetches only from this server. (Links the owner
    clicks, like the weather attribution, are fine.)"""
    from chforecast import appsignin, web
    client = world["client"]
    pages = {p: client.get(p, headers=ADMIN) for p in ("/", "/setup", "/favicon.ico")}
    pages["/app-signin"] = client.post("/app-signin", content=b"code=wrong",
                                       headers={"content-type": "application/x-www-form-urlencoded"})
    for f in sorted(web.WEB_DIR.iterdir()):
        if f.is_file():
            pages["/static/" + f.name] = client.get("/static/" + f.name)
    assert "/static/app.js" in pages and "/static/app.css" in pages and "/static/index.html" in pages
    for path, r in pages.items():
        assert r.status_code < 500, path
        if path.endswith((".ico",)):
            continue
        assert _outside(r.text) == [], (path, _outside(r.text))
    assert _outside(appsignin.EXPIRED_HTML) == []
    # the test itself sees outside loads
    assert _outside('<script src="https://cdn.jsdelivr.net/npm/x.js"></script>')
    assert _outside('<link rel="icon" href="//example.com/f.png">')
    assert _outside("fetch('https://example.com/x')")
    assert not _outside('<script src="static/app.js"></script><a href="https://open-meteo.com/">Open-Meteo</a>')
