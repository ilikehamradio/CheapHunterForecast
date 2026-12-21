"""The storage and import API (docs/api.md): exact shapes, admin-only access, Server-Sent Events, cancel, and the
web app's SFTP and SD-card routes."""
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from chforecast import imports
from chforecast.api import create_app
from chforecast.imports import Import

ADMIN = {"X-API-Token": "test-token"}
CONTRACT = [("GET", "/api/v1/admin/storage"), ("GET", "/api/v1/admin/imports"),
            ("GET", "/api/v1/admin/imports/events"), ("POST", "/api/v1/admin/imports/imp_x/cancel")]


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def share_key(client):
    r = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "Buddy", "scopes": ["forecast", "activity"]})
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.mark.parametrize("method,path", CONTRACT)
def test_admin_only(client, method, path):
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers={"X-API-Token": "wrong"}).status_code == 401
    assert client.request(method, path, headers=share_key(client)).status_code == 403


def test_storage_shape(client):
    d = client.get("/api/v1/admin/storage", headers=ADMIN).json()
    assert d == {"hardware": {"model": None, "is_pi": False},
                 "drive": {"present": False, "label": None, "fs": None, "total_bytes": None, "free_bytes": None,
                           "low_space": False},
                 "sftp": {"enabled": False, "port": 2222, "user": None, "fingerprint": None},
                 "auto_import": {"enabled": False, "supported": False, "reason": d["auto_import"]["reason"]}}
    assert "isn't running" in d["auto_import"]["reason"]


def test_storage_after_sftp_is_set_up(client, service):
    r = client.put("/web/api/admin/sftp", headers=ADMIN, json={"enabled": True})
    pw = r.json()["password"]
    assert len(pw) == 24
    d = client.get("/api/v1/admin/storage", headers=ADMIN).json()["sftp"]
    assert d["enabled"] and d["user"] == "upload" and d["fingerprint"].startswith("SHA256:")
    # the password is shown once only, and never again anywhere
    for path in ("/web/api/admin/storage", "/api/v1/admin/storage", "/web/api/admin/settings"):
        assert pw not in client.get(path, headers=ADMIN).text
    assert "password" not in client.put("/web/api/admin/sftp", headers=ADMIN, json={"enabled": True}).json()
    new = client.post("/web/api/admin/sftp/password", headers=ADMIN).json()["password"]
    assert new != pw
    client.put("/web/api/admin/sftp", headers=ADMIN, json={"enabled": False})


def test_imports_listing_and_cancel(client, service):
    hub = service.hub
    imp = Import(id="imp_live", source="sd", state="copying", card_label="BROWNING", camera="north",
                 files_total=10, bytes_total=1000, card_key="vfat:1234")
    hub.update(imp)
    old = Import(id="imp_old", source="sftp", state="done", started_at="2020-01-01T00:00:00+00:00")
    hub.update(old)
    d = client.get("/api/v1/admin/imports", headers=ADMIN).json()
    assert d["active"]["id"] == "imp_live" and [i["id"] for i in d["recent"]] == ["imp_live", "imp_old"]
    assert list(d["active"]) == ["id", "source", "card_label", "camera", "state", "files_total", "files_done",
                                 "files_skipped", "files_failed", "bytes_total", "bytes_done", "rate_bps", "eta_s", "started_at",
                                 "finished_at", "error", "safe_to_remove"]
    assert "card_key" not in json.dumps(d)
    asked = []
    hub.cancel_handlers["sd"] = asked.append
    r = client.post("/api/v1/admin/imports/imp_live/cancel", headers=ADMIN)
    assert r.status_code == 202 and r.json()["id"] == "imp_live" and asked == ["imp_live"]
    assert client.post("/api/v1/admin/imports/nope/cancel", headers=ADMIN).status_code == 404
    assert client.post("/api/v1/admin/imports/imp_old/cancel", headers=ADMIN).status_code == 409


def test_pick_a_camera_for_a_new_card(client, service):
    sent = []
    service.sd.send = lambda msg: sent.append(msg) or True
    service.hub.update(Import(id="imp_new", source="sd", state="detected", card_label="SPYPOINT",
                              card_key="exfat:AA-BB", safe_to_remove=True))
    r = client.post("/api/v1/admin/imports/imp_new/camera", headers=ADMIN, json={"camera": "ridge"})
    assert r.status_code == 200 and r.json()["camera"] == "ridge"
    assert {"op": "assign", "id": "imp_new", "camera": "ridge"} in sent
    assert any(m["op"] == "config" and m["cameras"] == {"exfat:AA-BB": "ridge"} for m in sent)
    assert client.post("/api/v1/admin/imports/imp_new/camera", headers=ADMIN,
                       json={"camera": "../etc"}).status_code == 422
    cards = client.get("/web/api/admin/storage", headers=ADMIN).json()["sd"]["cards"]
    assert cards == [{"card_key": "exfat:AA-BB", "camera": "ridge", "label": "SPYPOINT"}]
    assert client.post("/web/api/admin/sdcard/forget", headers=ADMIN,
                       json={"card_key": "exfat:AA-BB"}).json()["cards"] == []


def test_sd_toggle_tells_the_helper(client, service):
    sent = []
    service.started = True
    service.sd.send = lambda msg: sent.append(msg) or True
    assert client.put("/web/api/admin/sdcard", headers=ADMIN, json={"enabled": True}).json()["enabled"]
    assert sent[-1]["op"] == "config" and sent[-1]["enabled"] is True
    assert service.settings.sd_import


def test_use_the_library_as_the_photo_source(client, service):
    d = client.post("/web/api/admin/storage/use-library", headers=ADMIN).json()
    assert d["drive"]["uses_library"] and service.settings.source == d["drive"]["library_source"]


def test_key_management(client):
    import asyncssh
    k = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
    d = client.post("/web/api/admin/sftp/keys", headers=ADMIN, json={"key": k + " phone"}).json()
    assert d["keys"][0]["comment"] == "phone" and d["set_up"]
    assert client.post("/web/api/admin/sftp/keys", headers=ADMIN, json={"key": "nope"}).status_code == 400
    fp = d["keys"][0]["fingerprint"]
    assert client.post("/web/api/admin/sftp/keys/remove", headers=ADMIN, json={"fingerprint": fp}).json()["keys"] == []


# --------------------------------------------------------------------------- Server-Sent Events, through a real server
@pytest.fixture
def live(service):
    service.hub.ping_every = 0.3
    app = create_app(service)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(5)


def read_events(resp, want, timeout=8, until=None):
    out, name, end = [], None, time.monotonic() + timeout
    for line in resp.iter_lines():
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            out.append((name, json.loads(line[6:])))
            if until(out[-1]) if until else len(out) >= want:
                break
        if time.monotonic() > end:
            break
    return out


def test_event_stream(live, service, monkeypatch):
    with httpx.Client(timeout=10) as c:
        assert c.get(live + "/api/v1/admin/imports/events").status_code == 401
        with c.stream("GET", live + "/api/v1/admin/imports/events", headers=ADMIN) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            assert r.headers["cache-control"] == "no-cache" and r.headers["x-accel-buffering"] == "no"

            def feed():
                time.sleep(0.4)
                imp = Import(id="imp_sse", source="sd", state="detected", card_label="CAM")
                service.hub.update(imp)
                imp.state, imp.files_total, imp.bytes_total = "copying", 2, 100
                service.hub.update(imp)
                for i in range(20):                  # fast progress: throttled to about one a second
                    imp.bytes_done = i * 5
                    service.hub.update(imp)
                    time.sleep(0.05)
                imp.state, imp.safe_to_remove = "done", True
                service.hub.update(imp)
            threading.Thread(target=feed, daemon=True).start()
            evs = read_events(r, 0, until=lambda e: e[0] == "import" and e[1]["state"] == "done")
    names = [n for n, _ in evs]
    assert "ping" in names
    imps = [d for n, d in evs if n == "import"]
    states = [d["state"] for d in imps]
    assert states[0] == "detected" and "copying" in states and states[-1] == "done"
    assert len(imps) <= 5                              # 20 progress updates in a second didn't all go out
    assert imps[-1]["safe_to_remove"] is True


def test_event_stream_starts_with_the_active_import(live, service):
    service.hub.update(Import(id="imp_now", source="sftp", state="copying"))
    with httpx.Client(timeout=10) as c:
        with c.stream("GET", live + "/api/v1/admin/imports/events", headers=ADMIN) as r:
            first = read_events(r, 1)
    assert first == [("import", first[0][1])] and first[0][1]["id"] == "imp_now"


def test_event_stream_refuses_share_keys(live, client):
    key = share_key(client)
    with httpx.Client(timeout=10) as c:
        assert c.get(live + "/api/v1/admin/imports/events", headers=key).status_code == 403


# --------------------------------------------------------------------------- CORS for the app's WebView
APP_ORIGINS = ("https://localhost", "capacitor://localhost")
CORS_PATHS = ("/api/v1/admin/storage", "/api/v1/admin/imports", "/api/v1/admin/imports/events",
              "/api/v1/admin/imports/imp_x/cancel")


@pytest.mark.parametrize("origin", APP_ORIGINS)
@pytest.mark.parametrize("path", CORS_PATHS)
def test_preflight_for_the_app(client, origin, path):
    r = client.options(path, headers={"Origin": origin, "Access-Control-Request-Method": "GET",
                                      "Access-Control-Request-Headers": "authorization"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == origin                 # echoed, never *
    assert r.headers["access-control-allow-headers"] == "Authorization"
    assert "Origin" in r.headers["vary"]
    assert "access-control-allow-credentials" not in r.headers


@pytest.mark.parametrize("origin", APP_ORIGINS)
def test_app_origin_reads_with_the_token_only(client, origin):
    r = client.get("/api/v1/admin/storage", headers={"Origin": origin, **ADMIN})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
    assert "Origin" in r.headers["vary"] and "access-control-allow-credentials" not in r.headers
    assert client.get("/api/v1/admin/storage", headers={"Origin": origin}).status_code == 401
    assert client.get("/api/v1/admin/imports", headers={"Origin": origin, **share_key(client)}).status_code == 403


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost", "null", "https://localhost.evil.example"])
def test_foreign_origins_get_no_cors(client, origin):
    pre = client.options("/api/v1/admin/imports/events", headers={"Origin": origin,
                                                                   "Access-Control-Request-Method": "GET"})
    get = client.get("/api/v1/admin/storage", headers={"Origin": origin, **ADMIN})
    for r in (pre, get):
        assert not [h for h in r.headers if h.lower().startswith("access-control-")]


def test_other_routes_keep_their_cors(client):
    r = client.options("/api/v1/forecast", headers={"Origin": "https://localhost",
                                                    "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers                    # only the storage routes


def test_allowed_origins_add_to_the_app_origins(service):
    service.settings.allowed_origins = "https://app.example.com"
    c = TestClient(create_app(service))
    r = c.get("/api/v1/admin/imports", headers={"Origin": "https://app.example.com", **ADMIN})
    assert r.headers["access-control-allow-origin"] == "https://app.example.com"
    assert r.headers.get("access-control-allow-credentials") is None
    r = c.get("/api/v1/admin/imports", headers={"Origin": "https://localhost", **ADMIN})
    assert r.headers["access-control-allow-origin"] == "https://localhost"


def test_event_stream_with_cors(live):
    with httpx.Client(timeout=10) as c:
        with c.stream("GET", live + "/api/v1/admin/imports/events",
                      headers={"Origin": "capacitor://localhost", **ADMIN}) as r:
            assert r.headers["access-control-allow-origin"] == "capacitor://localhost"
            assert r.headers["x-accel-buffering"] == "no"


def test_pings_every_15_seconds_by_default(service):
    assert service.hub.ping_every == 15


def test_setup_info_says_pi_and_drive(client, service, monkeypatch):
    import os
    from pathlib import Path
    root = Path(os.environ["CHF_HOST_ROOT"])
    (root / "proc/device-tree").mkdir(parents=True)
    (root / "proc/device-tree/model").write_bytes(b"Raspberry Pi 4 Model B Rev 1.5\x00")
    d = client.get("/web/api/setup/info", headers=ADMIN).json()
    assert d["hardware"] == {"model": "Raspberry Pi 4 Model B Rev 1.5", "is_pi": True} and d["drive_present"] is False
