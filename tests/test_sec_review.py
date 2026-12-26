"""Security review: each test tries an attack and checks it fails with a plain error (made-up data only)."""
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import api, merge, pairing
from chforecast.api import create_app
from chforecast.sources import RcloneSource
from tests.test_merge import PW, photos_of, processed_backup, server, stage
from tests.test_share_guard import ADMIN, world  # noqa: F401  (the fixture)

WEB = Path(api.__file__).parent / "webapp"
XSS = '0" onmouseover="alert(1)'


# --------------------------------------------------------------------------- Content-Security-Policy
def test_pages_run_only_scripts_from_this_server(client_plain):
    csp = client_plain.get("/").headers["content-security-policy"]
    script = re.search(r"script-src ([^;]*)", csp).group(1).split()
    assert script == ["'self'"]                                  # no inline script, no eval, no other site
    for d in ("object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'", "form-action 'self'"):
        assert d in csp
    assert client_plain.get("/").headers["referrer-policy"] == "no-referrer"
    # so no page may hold an inline script or an inline event handler: they would stop working
    for page in ("index.html", "howto.html"):
        html = (WEB / page).read_text()
        assert all("src=" in tag for tag in re.findall(r"<script[^>]*>", html)), page
        assert not re.search(r"<[^>]+\son[a-z]+\s*=", html), page
    for js in WEB.glob("*.js"):
        src = js.read_text()
        assert not re.search(r"\bon(click|load|error|change|input|submit|mouseover)=", src), js.name
        assert "eval(" not in src and "new Function" not in src, js.name
    # the saved theme still loads first, from its own file
    assert client_plain.get("/static/theme.js").status_code == 200
    assert '<script src="static/theme.js"></script>' in (WEB / "index.html").read_text().split("</head>")[0]


@pytest.fixture
def client_plain(service):
    return TestClient(create_app(service))


# --------------------------------------------------------------------------- cookie changes from another page
SIGNED_IN = {"chf_token": "test-token"}


@pytest.mark.parametrize("site", ["same-site", "cross-site"])
def test_a_cookie_change_from_another_page_is_refused(service, site):
    # another service on the same domain (or another port of the same computer) posts with the owner's cookie
    c = TestClient(create_app(service), cookies=SIGNED_IN)
    before = pairing.get_token(service.settings)
    r = c.post("/web/api/pairing/rotate", headers={"Sec-Fetch-Site": site})
    assert r.status_code == 403 and "another page" in r.json()["detail"]
    assert pairing.get_token(service.settings) == before          # the admin key wasn't changed
    assert c.post("/web/api/pairing/code", headers={"Sec-Fetch-Site": site}).status_code == 403
    assert c.delete("/web/api/devices/1", headers={"Sec-Fetch-Site": site}).status_code == 403
    assert c.post("/web/api/logout", headers={"Sec-Fetch-Site": site}).status_code == 403


def test_the_servers_own_page_and_keyed_callers_still_work(service):
    c = TestClient(create_app(service), cookies=SIGNED_IN)
    assert c.post("/web/api/pairing/code", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert c.post("/web/api/pairing/code").status_code == 200        # a browser too old to say: as before
    assert c.get("/web/api/config", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200   # reads
    # the CheapHunter app (another origin) sends its key in a header: never refused for where it came from
    bare = TestClient(create_app(service))
    r = bare.post("/web/api/pairing/code", headers={**ADMIN, "Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 200
    # signing in sends the key itself in the body: allowed from anywhere, as before
    assert bare.post("/web/api/login", json={"token": "test-token"},
                     headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


# --------------------------------------------------------------------------- merge: markup in a merged file
@pytest.mark.parametrize("table,sql", [
    ("cameras", f"UPDATE cameras SET facing = '{XSS}'"),
    ("cameras", f"UPDATE cameras SET lat = '{XSS}'"),
    ("cameras", f"UPDATE cameras SET offset_hours = '{XSS}'"),
    ("cameras", "UPDATE cameras SET clock = '<img src=x>'"),
    ("properties", f"UPDATE properties SET lat = '{XSS}'"),
    ("detections", "UPDATE detections SET label = 'deer\" onfocus=\"x'"),
    ("detections", "UPDATE detections SET cat = '<b>'"),
    ("photos", f"UPDATE photos SET temp_f = '{XSS}'"),
])
def test_a_merged_file_with_markup_in_it_is_turned_down(tmp_path, table, sql):
    _, f = processed_backup(tmp_path, photos_of(), extra=lambda con: con.execute(sql))
    sv = server(tmp_path, "mine", photos_of())
    with pytest.raises(merge.MergeError) as e:
        stage(sv.settings, f, PW)
    msg = str(e.value)
    assert "never writes" in msg and "nothing was merged" in msg
    assert "onmouseover" not in msg and "<" not in msg              # names the field, never echoes the value
    assert not (sv.settings.data_dir / ".merge-test.db").exists()
    con = sqlite3.connect(sv.settings.db_path)
    assert all(not isinstance(v, str) for r in con.execute("SELECT lat, lon, facing FROM cameras") for v in r)


def test_an_ordinary_file_still_merges(tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", photos_of())
    assert stage(sv.settings, f, PW).exists()


def test_the_web_app_escapes_merged_values_too():
    # a second layer: numbers and labels put into attributes go through esc() (app.js, facing.js)
    app = (WEB / "app.js").read_text()
    for raw in ("data-a=\"' + g + '\"", "value=\"' + g + '\"", "data-gal=\"' + g + '\"", ": c.lat) + '\"",
                ": c.range_m) + '\"", "value=\"' + (c.offset_hours || 0)", "+ k.offset_hours + \" h\""):
        assert raw not in app, raw
    fac = (WEB / "facing.js").read_text()
    assert "rotate(' + (facing == null ? 0 : esc(facing))" in fac and "value=\"' + esc(v) + '\"" in fac


# --------------------------------------------------------------------------- share keys learn nothing about others
def test_a_limited_key_cant_tell_hidden_cameras_from_missing_ones(world):  # noqa: F811
    client, hdr = world["client"], world["one_cam"]
    for path in ("/api/v1/forecast", "/api/v1/visits", "/api/v1/sightings"):
        hidden = client.get(path, params={"cameras": "north"}, headers=hdr)
        missing = client.get(path, params={"cameras": "no-such-camera"}, headers=hdr)
        nope = client.get(path, params={"properties": "999"}, headers=hdr)
        assert hidden.status_code == missing.status_code == nope.status_code == 403, path
        assert hidden.json() == missing.json() == nope.json(), path
        assert "north" not in hidden.text and "no-such-camera" not in missing.text
    # the owner still gets the plain reason
    r = client.get("/api/v1/forecast", params={"cameras": "no-such-camera"}, headers=ADMIN)
    assert r.status_code == 404 and "no-such-camera" in r.json()["detail"]


# --------------------------------------------------------------------------- photo paths
@pytest.mark.parametrize("path", ["../secret.jpg", "cams/../../x.jpg", "/etc/passwd", "a//b.jpg", "./a.jpg"])
def test_a_cloud_source_reads_nothing_outside_its_folder(path, tmp_path):
    src = RcloneSource("nas:photos", config=tmp_path / "rclone.conf")
    src._run = lambda *a, **k: pytest.fail("rclone was asked for a path outside the folder")
    src.shared = False
    with pytest.raises(ValueError, match="outside the source"):
        src.read(path)
