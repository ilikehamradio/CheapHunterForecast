"""Security review: each test tries an attack and checks it fails with a plain error (made-up data only)."""
import json
import re
import shutil
import sqlite3
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import access, api, cli, devices, merge, pairing, web
from chforecast.api import create_app
from chforecast.sources import RcloneSource
from tests.conftest import FakeSource
from tests.test_merge import A, PW, T0, check, counts, dump, old_backup, photos_of, processed_backup, server, stage
from tests.test_merge import client as merge_client, me, quick_kdf  # noqa: F401  (fixtures)
from tests.test_share_guard import ADMIN, url, world  # noqa: F401  (the fixture)

WEB = Path(api.__file__).parent / "webapp"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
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


# A proxy's own sign-in (docs/reverse-proxy.md, "Protect everything") rides on every request the browser sends,
# other sites' too: an Authorization header that holds no key of this server must not switch the check off.
NO_KEY = ["Basic dXNlcjpwYXNz", "Bearer", "Bearer ", "Digest x", "Negotiate abc", "bearer", "Token test-token"]


@pytest.mark.parametrize("auth", NO_KEY)
def test_a_proxys_sign_in_header_doesnt_let_another_page_use_the_cookie(service, auth):
    c = TestClient(create_app(service), cookies=SIGNED_IN)
    assert c.post("/web/api/pairing/code", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    r = c.post("/web/api/pairing/code", headers={"Sec-Fetch-Site": "same-site", "Authorization": auth})
    assert r.status_code == 403 and "another page" in r.json()["detail"]
    r = c.delete("/web/api/devices/1", headers={"Sec-Fetch-Site": "cross-site", "Authorization": auth})
    assert r.status_code == 403
    # the server's own page behind that proxy still works: the cookie signs it in
    r = c.post("/web/api/pairing/code", headers={"Sec-Fetch-Site": "same-origin", "Authorization": auth})
    assert r.status_code == 200


@pytest.mark.parametrize("hdr", [{"Sec-Fetch-Site": "Same-Site"}, {"Sec-Fetch-Site": " cross-site "},
                                 {"Sec-Fetch-Site": "junk"}, {"Sec-Fetch-Site": ""},
                                 {"Sec-Fetch-Site": "same-site", "X-Api-Token": ""}])
def test_every_way_of_saying_another_page_is_refused(service, hdr):
    c = TestClient(create_app(service), cookies=SIGNED_IN)
    assert c.post("/web/api/pairing/code", headers=hdr).status_code == 403


@pytest.mark.parametrize("hdr", [{"Sec-Fetch-Site": "none"}, {"Sec-Fetch-Site": "Same-Origin"}, {}])
def test_the_servers_own_page_typed_addresses_and_old_browsers_pass(service, hdr):
    c = TestClient(create_app(service), cookies=SIGNED_IN)
    assert c.post("/web/api/pairing/code", headers=hdr).status_code == 200


def test_the_apps_session_cookie_is_guarded_too(service):
    c = TestClient(create_app(service), cookies={"chf_app": "whatever"})
    assert c.post("/web/api/pairing/code", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


@pytest.mark.parametrize("key", [{"X-API-Token": "test-token"}, {"Authorization": "Bearer test-token"},
                                 {"Authorization": "bearer test-token"},
                                 # behind the proxy's sign-in, a script sends the key beside the proxy's password
                                 {"X-API-Token": "test-token", "Authorization": "Basic dXNlcjpwYXNz"}])
def test_a_key_in_a_header_is_never_refused_for_where_it_came_from(service, key):
    for cookies in ({}, SIGNED_IN, {"chf_token": "stale"}):       # with or without a cookie riding along
        c = TestClient(create_app(service), cookies=cookies)
        r = c.post("/web/api/pairing/code", headers={**key, "Sec-Fetch-Site": "cross-site"})
        assert r.status_code == 200, (key, cookies)


def test_a_wrong_key_in_a_header_is_never_rescued_by_the_cookie(service):
    # the header's key is the one that's checked (web.token_of): a wrong one is 401 though the cookie is right
    c = TestClient(create_app(service), cookies=SIGNED_IN)
    for key in ({"X-API-Token": "nope"}, {"Authorization": "Bearer nope"}):
        r = c.post("/web/api/pairing/code", headers={**key, "Sec-Fetch-Site": "cross-site"})
        assert r.status_code == 401, key


def test_signing_out_from_another_page_is_refused_whatever_header_is_sent(service):
    # signing out reads the cookie itself (and removes that browser's device key), so a key in a header changes nothing
    with service.writer() as con:
        _, tok = devices.create(con, "Tablet", "2026-10-03T06:00:00")
    c = TestClient(create_app(service), cookies={"chf_token": tok})
    for extra in ({}, {"X-API-Token": "anything"}, {"Authorization": "Bearer anything"}, ADMIN):
        r = c.post("/web/api/logout", headers={"Sec-Fetch-Site": "same-site", **extra})
        assert r.status_code == 403, extra
    assert devices.lookup(service.reader(), tok) is not None      # still paired
    assert c.post("/web/api/logout", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert devices.lookup(service.reader(), tok) is None


def test_which_header_carries_a_key_is_decided_in_one_place():
    assert web.token_of("Bearer abc", "") == "abc" and web.token_of("bEaReR abc", "") == "abc"
    assert web.token_of("Basic dXNlcjpwYXNz", "xyz") == "xyz" and web.token_of("Bearer abc", "xyz") == "xyz"
    for auth in NO_KEY + [""]:
        assert web.token_of(auth, "") == "", auth
    src = (Path(api.__file__)).read_text()
    assert 'h.get(b"authorization") or' not in src and "web.token_of(" in src


# --------------------------------------------------------------------------- merge: markup in a merged file
@pytest.mark.parametrize("table,sql", [
    ("cameras", f"UPDATE cameras SET facing = '{XSS}'"),
    ("cameras", f"UPDATE cameras SET lat = '{XSS}'"),
    ("cameras", f"UPDATE cameras SET offset_hours = '{XSS}'"),
    ("cameras", "UPDATE cameras SET clock = '<img src=x>'"),
    ("properties", f"UPDATE properties SET lat = '{XSS}'"),
    ("detections", "UPDATE detections SET label = 'deer' || char(10) || '<b>'"),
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


# --------------------------------------------------------------------------- merge: what a real server writes
# Names, notes and species labels are free text. A server takes its labels as they are from the species list in its
# models folder (models.read_head), so a backup with "Mule deer" or "jabalí" is a real one and must come in.
HOSTILE = ['<img src=x onerror=alert(1)>', '" onfocus="alert(1)', "'-alert(1)-'", "</script><script>alert(1)</script>",
           '=HYPERLINK("http://x")', 'a,b"c', "deer]\\", "&lt;b&gt;"]
LABELS = ["Mule deer", "White-tailed deer", "jabalí", "deer (buck)", "d'Or", "鹿", "elk 🦌", "Fox & hound", "x" * 100,
          *HOSTILE]


def set_label(label, col="label"):
    return lambda con: con.execute(f"UPDATE detections SET {col} = ?", (label,))


REAL = [
    "UPDATE cameras SET lat = NULL, lon = NULL, facing = NULL, fov = NULL, range_m = NULL",
    "UPDATE cameras SET offset_hours = -5.25, clock = 'always_std'",
    "UPDATE cameras SET offset_hours = -24, facing = 0, fov = 360, range_m = 150",
    "UPDATE cameras SET name = 'Arroyo ñ — café <north> & \"creek\" ''s', note = '" + "x" * 500 + "'",
    "UPDATE cameras SET note = 'gate code on the post' || char(10) || 'second line' || char(9) || 'tabbed'",
    "UPDATE properties SET lat = NULL, lon = NULL, name = 'Bären-Wald <2>'",
    "UPDATE photos SET temp_f = -40, ir = 1, persons = 3",
    "UPDATE photos SET temp_f = NULL, ir = NULL",
    "UPDATE photos SET profile = NULL, error = NULL, processed_at = NULL",
    "UPDATE photos SET error = 'OSError(''image file is truncated'')' || char(10) || 'second line'",
    "UPDATE detections SET label = 'none', label_source = 'user', label_prob = 1.0, label_head = NULL",
    "UPDATE detections SET label = 'animal', label_source = 'unclassified', label_prob = 1.0",
    "UPDATE detections SET label_head = 'pre7', alt_label = 'deer', alt_prob = 0.0, flag = 'repeat'",
    "UPDATE detections SET label_source = ''",
    "UPDATE detections SET label = NULL, label_prob = NULL, label_source = NULL, cat = 'person'",
    "UPDATE detections SET x = 0, y = 0, w = 1, h = 1, conf = 1.0",
    "DELETE FROM detections",
    "DELETE FROM embeddings",
    # times: every version wrote 'YYYY-MM-DDTHH:MM:SS'; a photo with no readable time has none, and photos
    # processed before the camera time was kept have only the corrected one
    "UPDATE photos SET ts = NULL, cam_time = NULL",
    "UPDATE photos SET cam_time = NULL",
    "UPDATE photos SET ts = '', cam_time = ''",
    "UPDATE photos SET cam_time = '2000-01-01T00:00:00', ts = '2000-01-01T00:00:00'",      # a camera's clock reset
    "UPDATE photos SET cam_time = '2099-12-31T23:59:59', ts = '2099-12-31T23:59:59'",
    "UPDATE photos SET cam_time = '2024-02-29T12:00:00', ts = '2024-02-29T12:00:00'",
]


@pytest.mark.parametrize("sql", REAL)
def test_values_a_real_server_writes_still_merge(tmp_path, sql):
    _, f = processed_backup(tmp_path, photos_of(), extra=lambda con: con.execute(sql))
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    p = stage(sv.settings, f, PW)
    res = merge.apply(sv.settings, p)                               # and the merge itself goes through
    assert res["merged"] + res["duplicates"] == 6 and counts(sv.reader()) == {"done": 6}


@pytest.mark.parametrize("label", LABELS)
@pytest.mark.parametrize("col", ["label", "alt_label"])
def test_any_species_name_a_server_can_have_still_merges(tmp_path, label, col):
    _, f = processed_backup(tmp_path, photos_of(), extra=set_label(label, col))
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    assert merge.apply(sv.settings, stage(sv.settings, f, PW))["merged"] == 6
    assert {r[0] for r in sv.reader().execute(f"SELECT {col} FROM detections")} == {label}   # as it was, unchanged


def test_an_empty_backup_merges_nothing_and_says_so(tmp_path):
    _, f = processed_backup(tmp_path, FakeSource())                 # the other server never found a photo
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    p = stage(sv.settings, f, PW)
    assert merge.preview(sv.settings, p)["match"] == 0
    assert merge.apply(sv.settings, p)["merged"] == 0 and counts(sv.reader()) == {"queued": 6}


@pytest.mark.parametrize("version", [2, 3, 4])
def test_an_older_backup_with_no_times_and_odd_names_still_merges(tmp_path, version):
    f = old_backup(tmp_path, version)                               # no flag, alt_label, embeddings... columns
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    p = stage(sv.settings, f, None)
    assert merge.apply(sv.settings, p)["merged"] == 6


def test_a_card_dumped_weeks_late_with_unicode_names_merges(tmp_path):
    # a camera whose card was read six weeks after the photos were taken, in two batches, named in the owner's words
    src = FakeSource()
    for i in range(3):
        src.add(f"Cañón norte/IMG_{i:04d}.JPG", T0 - timedelta(days=45, minutes=-7 * i))
    for i in range(3, 6):
        src.add(f"Cañón norte/IMG_{i:04d}.JPG", T0 - timedelta(days=2, minutes=-7 * i))

    def extra(con):
        con.execute("UPDATE cameras SET name = 'Cañón «norte» 鹿 <b>', note = 'línea 1' || char(10) || 'línea 2'")
        con.execute("UPDATE photos SET queued_at = '2026-11-20T08:00:00', processed_at = '2026-11-20T09:00:00'")
    _, f = processed_backup(tmp_path, src, extra=extra)
    sv = server(tmp_path, "mine", FakeSource())                     # this server hasn't found them yet
    p = stage(sv.settings, f, PW)
    res = merge.apply(sv.settings, p, add_unseen=True)
    assert res["merged"] == 6 and len(res["cameras_added"]) == 1
    con = sv.reader()
    assert con.execute("SELECT name FROM cameras WHERE camera = ?", res["cameras_added"]).fetchone()[0] \
        == "Cañón «norte» 鹿 <b>"
    assert con.execute("SELECT count(*) FROM sightings").fetchone()[0] > 0


# --------------------------------------------------------------------------- merge: what no server writes
# Each is refused before anything is merged, with a message that names the field and never repeats the value.
ODD = [
    # times (photos.ts, photos.cam_time): merge.apply reads them, so junk used to stop it halfway
    ("UPDATE photos SET ts = 'not a time', cam_time = NULL", "time"),
    ("UPDATE photos SET cam_time = '<img src=x onerror=alert(1)>'", "camera time"),
    ("UPDATE photos SET cam_time = 'not a time' WHERE photo_id = 6", "camera time"),      # the last one only
    ("UPDATE photos SET cam_time = '2026-10-03 06:00:00'", "camera time"),                # a space, not T
    ("UPDATE photos SET cam_time = '2026-10-03T06:00'", "camera time"),                   # no seconds
    ("UPDATE photos SET cam_time = '2026-10-03T06:00:00Z'", "camera time"),
    ("UPDATE photos SET cam_time = '2026-10-03T06:00:00.5'", "camera time"),
    ("UPDATE photos SET cam_time = '2026-10-03T06:00:00+01:00'", "camera time"),
    ("UPDATE photos SET cam_time = '2026-02-30T06:00:00'", "camera time"),
    ("UPDATE photos SET cam_time = '2026-13-01T06:00:00'", "camera time"),
    ("UPDATE photos SET cam_time = '2026-10-03T24:00:00'", "camera time"),
    ("UPDATE photos SET cam_time = '2026-10-03T06:00:60'", "camera time"),
    ("UPDATE photos SET cam_time = '2026-1-3T6:0:0'", "camera time"),
    ("UPDATE photos SET cam_time = '0000-01-01T00:00:00'", "camera time"),
    ("UPDATE photos SET cam_time = '0001-01-01T00:00:00'", "camera time"),                # a clock fix would overflow
    ("UPDATE photos SET cam_time = '9999-12-31T23:59:59'", "camera time"),
    ("UPDATE photos SET cam_time = '٢٠٢٦-10-03T06:00:00'", "camera time"),
    ("UPDATE photos SET ts = 20261003060000", "time"),
    ("UPDATE photos SET ts = 1.5", "time"),
    ("UPDATE photos SET cam_time = x'00ff'", "camera time"),
    ("UPDATE photos SET cam_time = CAST(x'ff' AS TEXT)", "camera time"),                  # not readable text at all
    # paths: a source lists only paths inside the photo folder
    ("UPDATE photos SET path = '../../etc/passwd' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = '/etc/passwd' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = 'cams/../../x.jpg' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = '..' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = 'a//b.jpg' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = './a.jpg' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = '' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = 'a' || char(10) || 'b.jpg' WHERE photo_id = 1", "path"),
    ("UPDATE photos SET path = x'612e6a7067' WHERE photo_id = 1", "path"),
    # the wrong kind of value where the merge copies it as it is
    ("UPDATE photos SET size = 'big'", "size"),
    ("UPDATE photos SET size = -1", "size"),
    ("UPDATE photos SET status = x'00'", "status"),
    ("UPDATE photos SET profile = x'00ff'", "profile"),
    ("UPDATE photos SET processed_at = x'00'", "processed_at"),
    ("UPDATE detections SET label = x'6465'", "animal label"),
    ("UPDATE detections SET label = 'deer' || char(0) || 'x'", "animal label"),
    ("UPDATE detections SET label = 'deer' || char(27) || '[2J'", "animal label"),
    ("UPDATE detections SET label = 'deer' || char(133)", "animal label"),
    ("UPDATE detections SET label = CAST(x'ff' AS TEXT)", "animal label"),
    ("UPDATE detections SET label = '" + "x" * 101 + "'", "animal label"),
    ("UPDATE detections SET alt_label = 'a' || char(13) || 'b'", "second animal label"),
    ("UPDATE detections SET flag = x'01'", "flag"),
    ("UPDATE detections SET label_source = 'm' || char(10)", "label_source"),
    ("UPDATE detections SET label_head = '" + "h" * 101 + "'", "label_head"),
    ("UPDATE detections SET conf = 'nan'", "conf"),
    ("UPDATE detections SET label_prob = 9e999", "label_prob"),
    ("UPDATE cameras SET note = x'00ff'", "note"),
    ("UPDATE cameras SET name = 'creek' || char(27) || '[2J'", "name"),
    ("UPDATE cameras SET name = '" + "n" * 301 + "'", "name"),
    ("UPDATE cameras SET name_set = 'yes'", "name_set"),
    ("UPDATE properties SET name = x'41'", "name"),
    ("UPDATE properties SET note = 'a' || char(0) || 'b'", "note"),
    ("UPDATE embeddings SET vec = 12", "stored features"),
    ("UPDATE embeddings SET vec = 'text'", "stored features"),
]


@pytest.mark.parametrize("sql,field", ODD)
def test_a_file_with_values_no_server_writes_is_refused_before_anything_is_merged(tmp_path, sql, field):
    def extra(con):
        con.execute("PRAGMA foreign_keys = OFF")
        con.execute(sql)
    _, f = processed_backup(tmp_path, photos_of(), extra=extra)
    sv = server(tmp_path, "mine", photos_of(n=1))                   # five of the file's photos aren't found here yet
    sv.poll_once()
    before = dump(sv.settings.db_path)
    with pytest.raises(merge.MergeError) as e:
        stage(sv.settings, f, PW)
    msg = str(e.value)
    assert "never writes" in msg and "nothing was merged" in msg and "unchanged backup" in msg
    assert field in msg.split("(", 1)[1].split("): it was")[0]       # names the field...
    for part in ("<", "img", "not a time", "etc/passwd", "2026", "\x1b", "\x00", "xxxx", "big"):
        assert part not in msg, part                                 # ...never the value
    assert dump(sv.settings.db_path) == before and not (sv.settings.data_dir / ".merge-test.db").exists()
    assert not list(sv.settings.data_dir.glob(".merge-*"))           # and nothing of the file is left behind


# Odd values the merge never copies, or copies as text that every page escapes: no refusal, and a whole merge.
HARMLESS = [
    "UPDATE detections SET flag = '<b>', label_model = '\"><img src=x>'",
    "UPDATE photos SET profile = '\"><img src=x>', error = '<script>alert(1)</script>'",
    "UPDATE photos SET camera = NULL",
]


@pytest.mark.parametrize("sql", HARMLESS)
@pytest.mark.parametrize("unseen", [False, True])
def test_odd_text_that_is_only_ever_text_merges_whole(tmp_path, sql, unseen):
    def extra(con):
        con.execute("PRAGMA foreign_keys = OFF")
        con.execute(sql)
    _, f = processed_backup(tmp_path, photos_of(), extra=extra)
    sv = server(tmp_path, "mine", photos_of(n=1) if unseen else photos_of())
    sv.poll_once()
    p = stage(sv.settings, f, PW)
    merge.preview(sv.settings, p, unseen)
    res = merge.apply(sv.settings, p, unseen)
    assert res["merged"] == 6
    con = sqlite3.connect(sv.settings.db_path)
    assert not con.execute("SELECT 1 FROM photos WHERE path LIKE '%..%' OR path LIKE '/%'").fetchone()
    assert not con.execute("SELECT 1 FROM cameras WHERE camera IN ('..', '.', '')").fetchone()


def test_a_path_out_of_the_photo_folder_never_gets_in_even_with_add_unseen(tmp_path):
    def extra(con):
        con.execute("UPDATE photos SET path = '../../etc/passwd' WHERE photo_id = 1")
    _, f = processed_backup(tmp_path, photos_of(), extra=extra)
    sv = server(tmp_path, "mine", FakeSource())
    with pytest.raises(merge.MergeError, match=r"a photo.s path \(it must stay inside the photo folder\)"):
        stage(sv.settings, f, PW)
    con = sv.reader()
    assert con.execute("SELECT count(*) FROM photos").fetchone()[0] == 0
    assert not con.execute("SELECT 1 FROM cameras WHERE camera = '..'").fetchone()


def test_the_web_app_and_the_terminal_say_it_plainly(merge_client, me, tmp_path, monkeypatch, capsys):  # noqa: F811
    _, f = processed_backup(tmp_path, photos_of(),
                            extra=lambda con: con.execute("UPDATE photos SET cam_time = '<img src=x>'"))
    before = dump(me.settings.db_path)
    r = check(merge_client, f)
    assert r.status_code == 400
    assert r.json()["detail"] == ("this file has values a CheapHunter Forecast server never writes (a photo's camera "
                                  "time): it was edited or is damaged, so nothing was merged. Merge an unchanged "
                                  "backup instead")
    assert merge_client.get("/web/api/admin/merge", headers=A).json()["state"] == "idle"   # nothing to apply
    monkeypatch.setattr(cli.settings_store, "load_settings", lambda: me.settings)
    pwf = tmp_path / "pw"
    pwf.write_text(PW + "\n")
    with pytest.raises(SystemExit) as e:                             # one plain line, not a traceback
        cli.main(["merge-results", str(f), "--password-file", str(pwf), "--add-unseen"])
    assert str(e.value).startswith("merge failed: this file has values") and "a photo's camera time" in str(e.value)
    assert dump(me.settings.db_path) == before and not list(me.settings.data_dir.glob(".merge-*"))
    # the how-to quotes the message as the server sends it
    howto = (Path(api.__file__).parents[2] / "docs/howto/bring-in-results-from-another-server.md").read_text()
    assert "*this file has values a CheapHunter Forecast server never writes*" in howto


def test_the_refusal_names_a_camera_only_by_a_plain_id(tmp_path):
    def stage_with(sql):
        def extra(con):
            con.execute("PRAGMA foreign_keys = OFF")
            con.execute(sql)
        d = tmp_path / str(len(list(tmp_path.iterdir())))
        d.mkdir()
        _, f = processed_backup(d, photos_of(), extra=extra)
        with pytest.raises(merge.MergeError) as e:
            stage(server(d, "mine", photos_of()).settings, f, PW)
        return str(e.value)
    assert "(camera 'main': facing)" in stage_with("UPDATE cameras SET facing = 'north'")
    msg = stage_with("INSERT INTO cameras (camera, name, created_at, facing) VALUES ('<img src=x>', 'x', "
                     "'2026-01-01T00:00:00', 'north')")
    assert "(a camera's facing)" in msg and "<" not in msg


# --------------------------------------------------------------------------- hostile labels reach every page as text
def hostile_server(tmp_path, label):
    """This server after bringing in a backup whose every box has this label, a camera named with markup too."""
    def extra(con):
        con.execute("UPDATE detections SET label = ?, alt_label = ?", (label, label))
        con.execute("UPDATE cameras SET name = ?, note = ?", (label, label))
    _, f = processed_backup(tmp_path, photos_of(), extra=extra)
    sv = server(tmp_path, "mine", FakeSource())
    assert merge.apply(sv.settings, stage(sv.settings, f, PW), add_unseen=True)["merged"] == 6
    return sv


@pytest.mark.parametrize("label", HOSTILE)
def test_a_hostile_label_reaches_the_api_the_web_app_and_the_shared_view_only_as_json_text(tmp_path, label):
    from chforecast import forecast
    sv = hostile_server(tmp_path, label)
    forecast.rebuild(sv.reader(), sv.settings)
    c = TestClient(create_app(sv))
    r = c.post("/api/v1/share-keys", headers=A, json={"label": "Buddy", "scopes": ["forecast", "activity"]})
    assert r.status_code == 201, r.text
    share = {"Authorization": "Bearer " + r.json()["token"]}
    seen = 0
    for path in ("/web/api/season", "/api/v1/sightings", "/api/v1/visits", "/api/v1/forecast", "/api/v1/cameras",
                 "/api/v1/status", "/web/api/config"):
        for hdr in (A, share):
            r = c.get(path, headers=hdr)
            if r.status_code in (403, 404):
                continue                                              # not for a share key, or no forecast yet
            assert r.status_code == 200, (path, r.text[:200])
            assert r.headers["content-type"].startswith("application/json"), path     # never a page
            assert r.headers["x-content-type-options"] == "nosniff", path
            assert r.headers["content-security-policy"] == api.SecurityHeaders.CSP, path
            if label in json.dumps(r.json(), ensure_ascii=False) or label in str(r.json()):
                seen += 1
                assert json.loads(r.text) == r.json()                # whole, as a string: nothing cut or re-read
    assert seen >= 3, "the label should reach the season page and the app's lists"
    season = c.get("/web/api/season", headers=A).json()
    assert label in season["names"] or label in json.dumps(season, ensure_ascii=False)


@needs_node
def test_the_web_app_puts_a_hostile_label_into_its_pages_only_escaped():
    app = (WEB / "app.js").read_text()

    def const(name):
        m = re.search(r"^const " + re.escape(name) + r" = .*;$", app, re.M)
        assert m, name
        return m.group(0)
    picker = app[app.index("function picker() {"):app.index("\n}\n", app.index("function picker() {")) + 3]
    defs = ("globalThis.window = globalThis; require(%s); const chfPlain = window.chfPlain;\n" % json.dumps(str(WEB / "plain.js"))
            + "const HOSTILE = %s;\n" % json.dumps(HOSTILE)
            + "let animal = HOSTILE[0]; const F = null, S = {names: {}};\n"
            + "const groupsAll = () => ['buck', 'deer_all', ...HOSTILE];\n"
            + "\n".join(const(n) for n in ("esc", "nameOf", "nounOf", "nouns", "atOnce", "sureText")) + "\n" + picker)
    out = subprocess.run(["node", "-e", defs + "\nconsole.log(JSON.stringify({picker: picker(), "
                          "once: HOSTILE.map(g => atOnce(3, g)), esc: HOSTILE.map(esc)}));"],
                         capture_output=True, text=True, check=True).stdout
    got = json.loads(out)
    for html in [got["picker"], *got["once"]]:
        # what's left once the page's own tags are taken out holds no tag, and no attribute was broken out of
        assert not re.search(r"<(?!/?(div|button|select|option)\b)", html), html
        for tag in re.findall(r"<[^>]*>", html):
            assert re.fullmatch(r'</?[a-z]+(\s+[a-z-]+(="[^"<>]*")?)*\s*>', tag), tag
        assert "onerror=alert(1)>" not in html and 'onfocus="alert' not in html
    for raw, safe in zip(HOSTILE, got["esc"]):
        assert not re.search(r"[<>\"']", safe), raw
        assert f'data-a="{safe}"' in got["picker"] or f'value="{safe}"' in got["picker"], raw


def test_every_page_script_escapes_labels_and_names_where_it_builds_markup():
    # one esc() for all five characters in every script that builds markup, and no label put in unescaped
    full = "replace(/[&<>\"']/g"
    for name in ("app.js", "guest.js", "teach.js", "fixanimal.js", "models.js", "species.js", "plain.js",
                 "backup.js", "folders.js", "activity.js"):
        assert full in (WEB / name).read_text(), name
    app = (WEB / "app.js").read_text()
    for raw in ("' + nameOf(g) + '", '" + nameOf(g) + "', "' + g + '\"", '" + v[7] + "°F"', "+ nounOf(g) + \"<",
                "' + c.name + '", "' + k.name + '", "' + c.note + '"):
        assert raw not in app, raw
    fix = (WEB / "fixanimal.js").read_text()
    assert "data-label=\"' + esc(c.label)" in fix and "data-kind=\"' + esc(k.label)" in fix
    assert "[data-kind=\"' + CSS.escape(k || \"\")" in fix           # a label with a quote can't break the lookup
    guest = (WEB / "guest.js").read_text()
    assert "innerHTML" not in guest or "esc(" in guest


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


def test_no_share_route_tells_a_hidden_camera_from_a_missing_one(world):  # noqa: F811
    client = world["client"]
    for name in ("one_cam", "one_cam_photos"):
        hdr = world[name]
        for _, path in sorted(access.SHARE_ROUTES):
            for kind in ("cameras", "camera", "properties", "property", "property_id"):
                hid, mis = ("north", "no-such-camera") if kind.startswith("cam") else ("1", "999")
                a = client.get(url(path), params={kind: hid}, headers=hdr)
                b = client.get(url(path), params={kind: mis}, headers=hdr)
                assert (a.status_code, a.content) == (b.status_code, b.content), (name, path, kind)
    # photos: one of a hidden camera and one that doesn't exist
    hdr = world["one_cam_photos"]
    for _, path in sorted(access.SHARE_ROUTES):
        if "{" in path:
            a = client.get(url(path, world["north_photo"]), headers=hdr)
            b = client.get(url(path, 987654), headers=hdr)
            assert (a.status_code, a.content) == (b.status_code, b.content), path


# --------------------------------------------------------------------------- photo paths
@pytest.mark.parametrize("path", ["../secret.jpg", "cams/../../x.jpg", "/etc/passwd", "a//b.jpg", "./a.jpg"])
def test_a_cloud_source_reads_nothing_outside_its_folder(path, tmp_path):
    src = RcloneSource("nas:photos", config=tmp_path / "rclone.conf")
    src._run = lambda *a, **k: pytest.fail("rclone was asked for a path outside the folder")
    src.shared = False
    with pytest.raises(ValueError, match="outside the source"):
        src.read(path)
