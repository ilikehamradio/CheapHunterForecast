"""The forecast UX audit's Low items: plain words on photo captions, Settings rows and API errors, natural sort,
anti-framing headers, fewer needless requests. Made-up data only."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "chforecast" / "webapp"
APP = (WEB / "app.js").read_text()
CSS = (WEB / "app.css").read_text()
HTML = (WEB / "index.html").read_text()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def one_liner(name: str, src: str = APP) -> str:
    m = re.search(r"^const " + re.escape(name) + r" = .*;$", src, re.M)
    assert m, name
    return m.group(0)


def run_node(defs: str, expr: str):
    out = subprocess.run(["node", "-e", defs + "\nconsole.log(JSON.stringify(" + expr + "));"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_f22_status_card_keeps_words_whole():
    assert "dl.kv dd{margin:0;word-break:normal;overflow-wrap:anywhere}" in CSS


@needs_node
def test_f23_photo_badges_and_captions_in_plain_words():
    names = {"raccoon": "Raccoon", "fox": "Fox", "deer": "Deer (sex unknown)", "turkey": "Turkey",
             "deer_all": "All deer", "other": "Other animal", "doe": "Doe"}
    defs = ("globalThis.window = globalThis; require(%s); const chfPlain = window.chfPlain;\n" % json.dumps(str(WEB / "plain.js"))
            + "const S = {names: %s}, F = null;\n" % json.dumps(names)
            + "\n".join(one_liner(n) for n in ("esc", "nameOf", "nounOf", "nouns", "atOnce", "sureText")))
    out = run_node(defs, "[atOnce(7, 'raccoon'), atOnce(2, 'fox'), atOnce(3, 'deer'), atOnce(2, 'turkey'),"
                         " atOnce(4, 'deer_all'), atOnce(2, 'other'), atOnce(1, 'doe'),"
                         " sureText(0.93, 'raccoon'), sureText(0.75, 'raccoon'), sureText(0.3, 'raccoon')]")
    assert out == [" · 7 raccoons at once", " · 2 foxes at once", " · 3 deer at once", " · 2 turkeys at once",
                   " · 4 deer at once", " · 2 other animals at once", "",
                   "Very likely raccoon", "Probably raccoon", "Maybe raccoon"]
    assert "Checked by you" in APP and "AI guess" not in APP and "· ×" not in APP
    assert "model confidence" not in APP and 'Check them in <a href="#teach">Teach</a>.' in APP


def test_f24_f38_settings_rows_have_labels_plain_words_and_use_my_location():
    assert '["lat", "Where your cameras are", "ll"' in APP and '["weather_enabled", "Use the weather forecast", "bool"' in APP
    assert "Fetch weather" not in APP and "Default latitude" not in APP
    # every settings row's words are a <label for> its box (the location row names its two boxes itself)
    assert "'<label class=\"setlbl\" for=\"set-' + f[0] + '\">'" in APP
    assert "'<input type=\"checkbox\" class=\"bigck\" id=\"set-' + k + '\"" in APP
    assert "input.bigck{width:22px;height:22px" in CSS
    assert 'id="setgeo">📍 Use my location</button>' in APP and "navigator.geolocation.getCurrentPosition" in APP


def test_f25_no_new_access_key_button_when_the_key_is_set_at_install():
    assert "(p.rotate_blocked ? \"\" : '<button class=\"btn danger\" type=\"button\" id=\"rotate\">New access key</button>')" in APP
    assert "Want a new key? It’s set where the server was installed. <a href=\"howto#make-a-new-admin-token\">How to change it</a>" in APP
    assert "can’t be used here: ' + esc(p.rotate_blocked)" not in APP


def test_f26_feeder_times_as_chips_and_how_long_it_spins():
    assert "Drop times" not in APP and ">Burst<" not in APP and "s bursts" not in APP
    assert '<label for="fdnew">When it feeds</label>' in APP and 'id="fdadd">+ Add a time</button>' in APP
    assert '<input type="time" id="fdnew" data-nodirty' in APP and "How long it spins (seconds)" in APP


@needs_node
def test_f26_feeding_times_read_as_am_pm():
    assert run_node("const pad = n => String(n).padStart(2, '0');\n" + one_liner("hhmmText"),
                    "['06:30', '17:00', '00:05', '12:00'].map(hhmmText)") == ["6:30 AM", "5:00 PM", "12:05 AM", "12:00 PM"]


def test_f27_one_download_models_while_getting_started_shows():
    assert "const start = startCard();\n  if (ST && !ST.detector_installed && !start) b.push(" in APP
    assert 'morph($("banners"), start + b.map(' in APP


def test_f42_today_card_links_to_location_in_plain_words():
    assert "set LAT/LON" not in APP and "set LAT and LON" not in APP
    assert '<a href="#settings/location">Set your location for sun times</a>' in APP
    docs = ROOT / "docs" / "howto"
    for n in ("first-look-at-a-new-server.md", "messages-you-may-see.md", "set-the-location-and-time-zone.md"):
        assert "LAT and LON aren't set" not in (docs / n).read_text(), n


# the whole policy, word for word: a change to it is a decision, never a side effect
CSP_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; "
              "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
              "frame-ancestors 'none'")


def test_f35_every_answer_refuses_framing_and_sniffing(service):
    from fastapi.testclient import TestClient

    from chforecast.api import create_app
    c = TestClient(create_app(service))
    for path, hdr in (("/", {}), ("/api/v1/health", {}), ("/api/v1/status", {}), ("/api/v1/status", {"X-API-Token": "test-token"}),
                      ("/static/app.js", {}), ("/nope", {})):
        r = c.get(path, headers=hdr)
        assert r.headers["x-frame-options"] == "DENY", path
        assert r.headers["content-security-policy"] == CSP_POLICY, path
        assert r.headers.get_list("content-security-policy") == [CSP_POLICY], path
        assert r.headers["referrer-policy"] == "no-referrer", path
        assert r.headers["x-content-type-options"] == "nosniff", path
        assert r.headers.get_list("x-content-type-options") == ["nosniff"], path


@needs_node
def test_f36_a_picked_property_with_no_photos_says_so_and_offers_the_way_back():
    i, j = APP.index("const picked = () =>"), APP.index("let CAMS_ALL = false;")
    defs = ("let S, SELV; const selValue = () => SELV, selLabel = () => 'Unit 4', propsWithCams = () => [1, 2];\n" + APP[i:j])
    out = run_node(defs, "(() => { const r = [];"
                         " S = {selection: {all: false, cameras: ['a', 'b', 'c'], properties: [4]}}; SELV = 'p:4'; r.push(nothingFrom(), allWord());"
                         " SELV = 'c:a'; S.selection.cameras = ['a']; r.push(nothingFrom());"
                         " S = {selection: {all: true, cameras: ['a']}}; r.push(nothingFrom(), picked()); return r; })()")
    assert out == ["No photos from Unit 4 yet. Its 3 cameras have sent nothing so far.", "Show all properties",
                   "No photos from Unit 4 yet. It has sent nothing so far.", "No photos yet.", False]
    assert 'id="camsall">Show all \' + every.length + " cameras</button>' in APP
    assert "(!T.photos ? '<p class=\"note\">' + esc(nothingFrom())" in APP


@needs_node
def test_f41_cameras_and_properties_in_natural_order():
    defs = one_liner("natCmp") + "\n" + one_liner("byName")
    out = run_node(defs, "byName([{camera: 'cam18', name: 'Trail camera number 18'}, {camera: 'cam27', name: 'Trail camera number 27'},"
                         " {camera: 'cam9', name: 'trail camera number 9'}, {camera: 'cam10', name: 'Trail camera number 10'}]).map(c => c.camera)")
    assert out == ["cam9", "cam10", "cam18", "cam27"]
    # every place the season data is taken in sorts it: reload, the shared view, and the quiet refresh after a fix
    assert APP.count("S.cameras = byName(S.cameras); S.properties = byName(S.properties);") == 3
    assert APP.count("S = keyed(s);") == 3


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
    js = APP[APP.rindex("const st = window.chfSetup && window.chfSetup.status;"):]
    assert js.index("if (st && st.claimed && st.owner === false) { showLogin(); return; }") < js.index("start();")
    assert "window.chfSetup.status = st;" in (WEB / "setup.js").read_text()


def test_the_cameras_tables_settings_link_opens_cameras_and_properties():
    # QA round 2: "Rename them, move them… or fix their clocks in Settings" opened Settings at Status, not where
    # cameras are edited
    i = APP.index("function renderCameras() {")
    body = APP[i:APP.index("\n}\n", i)]
    assert 'fix their clocks in <a href="#settings/cameras">Settings</a>' in body and 'href="#settings">' not in body
    assert '["cameras", "Cameras & properties"]' in APP


@needs_node
def test_a_picked_camera_with_no_photos_isnt_shown_as_a_new_server():
    # QA round 2: picking a camera that has sent nothing showed "Getting started" (with "1,685 so far") and a season
    # log saying "No photos processed yet. Add photos…" with Upload buttons, on a busy server. Like Patterns and
    # Photos (F36), the season log now says nothing came from the pick and offers the way back; no start card.
    i, j = APP.index("function startCard() {"), APP.index("function renderBanners() {")
    defs = ("let GUEST = null, S, ST = {queue: {done: 9, pending: 0}, detector_installed: true}, PICK;"
            " const picked = () => PICK, esc = x => x, nextButtons = () => '', FORECAST_NEEDS = '';\n" + APP[i:j])
    out = run_node(defs, "(() => { const r = []; S = {first: null}; PICK = true; r.push(startCard());"
                         " PICK = false; r.push(startCard().includes('Getting started')); return r; })()")
    assert out == ["", True]
    k = APP.index("function renderLog() {")
    log = APP[k:APP.index("$(\"daycard\").hidden = false;", k)]
    assert log.index("if (!S.first && picked())") < log.index("No photos processed yet.")
    assert "esc(nothingFrom()) + ' <button type=\"button\" class=\"btn\" data-selall>' + esc(allWord())" in log
    assert 'showAllButtons($("cal"));' in log and 'showAllButtons($("photos"));' in APP
    assert 'const showAllButtons = el => el.querySelectorAll("[data-selall]").forEach(b => b.onclick = () => selChange("all"));' in APP
