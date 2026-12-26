"""Web-app admin: settings saved in the database, and connecting photo sources. No provider is ever contacted:
the sign-in test only reads the redirect URL from the local rclone listener, then cancels."""
import shutil
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import admin_web
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
needs_rclone = pytest.mark.skipif(shutil.which("rclone") is None, reason="rclone not installed")


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


@pytest.fixture
def auth_port(client):
    """A sign-in with the real rclone: it always listens on 127.0.0.1:53682 (connect.AUTH_PORT, the address its
    built-in sign-ins send the browser back to, so it can't be moved). Tests run side by side (pytest -n, or another
    checkout's run) take turns on it through a lock held by this machine, and the sign-in is canceled afterwards
    even when the test fails, so no rclone is left holding the port for the next one."""
    import fcntl
    from chforecast import connect
    # /tmp, not TMPDIR: the port is the machine's, and another checkout's run may have its own TMPDIR
    with open(f"/tmp/chforecast-tests-port-{connect.AUTH_PORT}.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            client.post("/web/api/admin/sources/oauth/cancel", headers=A)


def visits(service):
    return [tuple(r) for r in service.reader().execute("SELECT start_ts, end_ts FROM visits ORDER BY start_ts")]


def test_settings_override_env_and_apply_live(client, service, source):
    s = service.settings
    r = client.get("/web/api/admin/settings", headers=A).json()
    assert r["values"]["visit_gap_minutes"] == 10 and r["overridden"] == []
    assert client.put("/web/api/admin/settings", headers=A, json={"lat": 33.3}).status_code == 422
    assert client.put("/web/api/admin/settings", headers=A, json={"source": "ftp://x"}).status_code == 422
    assert client.put("/web/api/admin/settings", headers=A, json={"poll_minutes": 0}).status_code == 422

    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    source.add("feeder/b.jpg", datetime(2026, 11, 1, 6, 20))
    service.poll_once()
    service.work_once()
    assert len(visits(service)) == 2
    r = client.put("/web/api/admin/settings", headers=A,
                   json={"visit_gap_minutes": 30, "lat": 33.3, "lon": -108.45, "public_url": "https://f.example/"})
    assert r.status_code == 200, r.text
    assert s.visit_gap_minutes == 30 and s.lat == 33.3 and s.public_url == "https://f.example"
    assert visits(service) == [("2026-11-01T06:00:00", "2026-11-01T06:20:00")]      # regrouped at once
    assert set(r.json()["overridden"]) == {"visit_gap_minutes", "lat", "lon", "public_url"}

    # a restart keeps the web-app values over .env
    from chforecast.config import Settings
    from chforecast.service import Service
    fresh = Settings(data_dir=s.data_dir, source=s.source, tz=s.tz, weather_enabled=False, api_token="test-token")
    assert Service(fresh, detector=None, classifier=None, source=source).settings.visit_gap_minutes == 30

    r = client.delete("/web/api/admin/settings/visit_gap_minutes", headers=A).json()
    assert s.visit_gap_minutes == 10 and "visit_gap_minutes" not in r["overridden"]
    assert len(visits(service)) == 2


def test_share_keys_cannot_reach_admin(client):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    assert client.get("/web/api/admin/settings", headers=h).status_code == 403
    assert client.get("/web/api/admin/sources", headers=h).status_code == 403


def test_local_browse_and_source_test(client, tmp_path, monkeypatch):
    base = tmp_path / "photos"
    (base / "feeder" / "2026-11").mkdir(parents=True)
    (base / "creek").mkdir()
    (base / "feeder" / "2026-11" / "IMG_1.JPG").write_bytes(b"x")
    (base / "creek" / "IMG_2.jpg").write_bytes(b"y")
    monkeypatch.setattr(admin_web, "LOCAL_BASE", base)
    # the router reads LOCAL_BASE at request time through the module
    b = client.get("/web/api/admin/sources/browse", headers=A, params={"remote": "local"}).json()
    assert b == {"path": "", "dirs": ["creek", "feeder"], "jpgs": 0}
    assert client.get("/web/api/admin/sources/browse", headers=A,
                      params={"remote": "local", "path": "../.."}).status_code == 400
    t = client.post("/web/api/admin/sources/test", headers=A, json={"source": f"local:{base}"}).json()
    assert {k: t[k] for k in ("ok", "photos", "cameras", "cut", "wrapper", "change")} == {
        "ok": True, "photos": 2, "cameras": {"feeder": 1, "creek": 1}, "cut": False, "wrapper": None, "change": None}
    assert [c["name"] for c in t["camera_list"]] == ["Creek", "Feeder"]
    assert client.post("/web/api/admin/sources/test", headers=A,
                       json={"source": "local:/no/such/dir"}).json()["ok"] is False


@needs_rclone
def test_oauth_start_gives_provider_url_and_cancel_cleans_up(client, auth_port):
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "drive", "name": "gd"})
    assert r.status_code == 200, r.text
    url = r.json()["auth_url"]
    assert url.startswith("https://accounts.google.com/") and "drive.readonly" in url
    assert client.get("/web/api/admin/sources", headers=A).json()["pending"] == {
        "kind": "oauth", "provider": "drive", "label": "Google Drive (read-only)", "step": "oauth"}
    bad = client.post("/web/api/admin/sources/oauth/finish", headers=A,
                      json={"url": "http://localhost:53682/?code=abc&state=wrong"})
    assert bad.status_code == 400 and "doesn't belong" in bad.json()["detail"]
    assert client.post("/web/api/admin/sources/oauth/finish", headers=A,
                       json={"url": "https://evil.example/?code=x"}).status_code == 400
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)
    out = client.get("/web/api/admin/sources", headers=A).json()
    assert out["pending"] is None and out["remotes"] == []


# ---------------------------------------------------------------- own OAuth client (Google Drive and the others)
# A fake rclone stands in for the real one: it records its command lines, keeps its "remotes" in a JSON file, and
# prints a local sign-in link like rclone's. Nothing is signed in to and no provider is contacted.
GCID = "123456789012-fakeclientid.apps.googleusercontent.com"
GSECRET = "GOCSPX-fake-secret-never-shown"

FAKE_RCLONE = r'''#!{python}
import json, os, sys, time
from pathlib import Path
d = Path({d!r}); state = d / "remotes.json"; log = d / "calls.jsonl"
args = sys.argv[1:]
with log.open("a") as f:
    f.write(json.dumps(args) + "\n")
rem = json.loads(state.read_text()) if state.exists() else {{}}
if args[:2] == ["config", "dump"]:
    print(json.dumps(rem))
elif args[:2] == ["config", "delete"]:
    rem.pop(args[2], None); state.write_text(json.dumps(rem))
elif args[:2] == ["config", "create"]:
    name, typ, rest = args[2], args[3], [a for a in args[4:] if a != "--"]
    opts = dict(zip(rest[::2], rest[1::2])); opts.pop("config_is_local", None); opts["type"] = typ
    rem[name] = opts; state.write_text(json.dumps(rem))
    Path(os.environ["RCLONE_CONFIG"]).touch()      # the real one writes the remote here before sign-in finishes
    if (d / "fail").exists():
        # what a failing rclone might print: the config it was given, secret and all
        print("[" + name + "]"); print("client_secret = " + opts.get("client_secret", "")); print("Error: " + opts.get("client_secret", ""))
        sys.exit(1)
    print("Please go to the following link: http://127.0.0.1:53682/auth?state=fakestate", flush=True)
    time.sleep(60)
'''


@pytest.fixture
def fake_rclone(tmp_path, monkeypatch):
    import sys
    from chforecast import connect
    d = tmp_path / "fake-rclone"
    d.mkdir()
    exe = d / "rclone"
    exe.write_text(FAKE_RCLONE.format(python=sys.executable, d=str(d)))
    exe.chmod(0o755)
    real_which = shutil.which
    monkeypatch.setattr(connect.shutil, "which", lambda n, *a, **k: str(exe) if n == "rclone" else real_which(n, *a, **k))
    seen = []
    monkeypatch.setattr(connect, "_follow_once", lambda link: seen.append(link) or
                        "https://accounts.google.com/o/oauth2/auth?client_id=x&state=fakestate")

    def calls():
        import json
        log = d / "calls.jsonl"
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    yield d, calls, seen
    import subprocess
    subprocess.run(["pkill", "-f", str(exe)], check=False)       # a sign-in a failed test left waiting


def test_own_client_options():
    from chforecast.connect import ConnectError, own_client
    assert own_client("drive") == {} and own_client("drive", "  ", " ") == {}
    assert own_client("drive", f" {GCID} ", f" {GSECRET}\n") == {"client_id": GCID, "client_secret": GSECRET}
    assert own_client("onedrive", "abc-123", "s3cr3t") == {"client_id": "abc-123", "client_secret": "s3cr3t"}
    for bad in [("drive", GCID, ""), ("drive", "", GSECRET), ("drive", "not-google", GSECRET),
                ("drive", GCID, "two words")]:
        with pytest.raises(ConnectError) as e:
            own_client(*bad)
        assert GSECRET not in str(e.value)


def test_scrub_takes_secrets_out_of_rclone_output():
    from chforecast.connect import scrub
    out = scrub(f"[gd] client_secret = {GSECRET} Error: bad {GSECRET}", [GSECRET])
    assert GSECRET not in out and "client_secret = ***" in out
    assert "token = ***" in scrub('token = {"access_token":"ya29.x"}')
    assert scrub("nothing secret here") == "nothing secret here"


def test_drive_sign_in_with_own_client_passes_it_to_rclone(client, fake_rclone, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    d, calls, seen = fake_rclone
    r = client.post("/web/api/admin/sources/oauth/start", headers=A,
                    json={"provider": "drive", "name": "gd", "client_id": f" {GCID} ", "client_secret": f"{GSECRET} "})
    assert r.status_code == 200, r.text
    assert GSECRET not in r.text
    assert seen == ["http://127.0.0.1:53682/auth?state=fakestate"]       # only rclone's local link is followed
    create = [c for c in calls() if c[:2] == ["config", "create"]]
    assert create == [["config", "create", "gd", "drive", "--", "scope", "drive.readonly", "client_id", GCID,
                       "client_secret", GSECRET, "config_is_local", "true"]]
    out = client.get("/web/api/admin/sources", headers=A)
    assert GSECRET not in out.text
    assert out.json()["remotes"] == [{"name": "gd", "type": "drive", "connected": False, "client_id": GCID,
                                      "client_secret_set": True, "label": "Google Drive",
                                      "edit": "oauth", "provider": "drive"}]
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []
    assert not any(GSECRET in rec.getMessage() for rec in caplog.records)


def test_drive_sign_in_without_own_client_uses_rclones_default(client, fake_rclone):
    d, calls, _ = fake_rclone
    assert client.post("/web/api/admin/sources/oauth/start", headers=A,
                       json={"provider": "drive", "name": "gd", "client_id": "", "client_secret": ""}).status_code == 200
    assert [c for c in calls() if c[:2] == ["config", "create"]] == [
        ["config", "create", "gd", "drive", "--", "scope", "drive.readonly", "config_is_local", "true"]]
    rem = client.get("/web/api/admin/sources", headers=A).json()["remotes"]
    assert rem[0]["client_id"] == "" and rem[0]["client_secret_set"] is False
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)


def test_onedrive_sign_in_asks_rclone_for_read_only_scopes(client, fake_rclone):
    d, calls, _ = fake_rclone
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "onedrive", "name": "od"})
    assert r.status_code == 200, r.text
    assert [c for c in calls() if c[:2] == ["config", "create"]] == [
        ["config", "create", "od", "onedrive", "--", "access_scopes",
         "Files.Read Files.Read.All Sites.Read.All offline_access", "config_is_local", "true"]]
    rem = client.get("/web/api/admin/sources", headers=A).json()["remotes"]
    assert rem[0]["type"] == "onedrive" and "problem" not in rem[0]          # read-only: nothing to fix
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)


def test_own_client_secret_stays_out_of_errors(client, fake_rclone, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    d, calls, _ = fake_rclone
    (d / "fail").touch()
    r = client.post("/web/api/admin/sources/oauth/start", headers=A,
                    json={"provider": "drive", "name": "gd", "client_id": GCID, "client_secret": GSECRET})
    assert r.status_code == 400 and "didn't start" in r.text and "rclone" not in r.text
    assert GSECRET not in r.text
    logged = " ".join(rec.getMessage() for rec in caplog.records)
    assert "***" in logged and GSECRET not in logged
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []    # the half-made remote is gone
    # bad input is refused before rclone runs, and the reply doesn't echo the secret
    n = len(calls())
    for body in [{"client_id": GCID, "client_secret": ""}, {"client_id": "x", "client_secret": GSECRET},
                 {"client_id": GCID, "client_secret": GSECRET + "x" * 300}]:
        r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "drive", "name": "gd2", **body})
        assert r.status_code == 400 and GSECRET not in r.text, r.text
    assert len(calls()) == n
    assert not any(GSECRET in rec.getMessage() for rec in caplog.records)


@needs_rclone
def test_real_rclone_asks_microsoft_for_read_only_scopes(client, auth_port):
    """The bundled rclone with the read-only access_scopes: the sign-in address it hands out (read from its own
    local page, never opened) asks only for reading."""
    from urllib.parse import parse_qs, urlsplit
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "onedrive", "name": "od"})
    assert r.status_code == 200, r.text
    url = r.json()["auth_url"]
    assert url.startswith("https://login.microsoftonline.com/")
    scopes = set(parse_qs(urlsplit(url).query)["scope"][0].split())
    assert scopes == {"Files.Read", "Files.Read.All", "Sites.Read.All", "offline_access"}, scopes
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []


@needs_rclone
def test_real_rclone_asks_google_for_read_only_drive(client, auth_port):
    from urllib.parse import parse_qs, urlsplit
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "drive", "name": "gd"})
    assert r.status_code == 200, r.text
    scopes = parse_qs(urlsplit(r.json()["auth_url"]).query)["scope"][0].split()
    assert scopes == ["https://www.googleapis.com/auth/drive.readonly"], scopes
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)


@needs_rclone
def test_own_client_goes_into_rclone_conf_only(client, service, auth_port):
    """The real rclone, with a made-up client: its local link is read, Google is never contacted."""
    import configparser
    r = client.post("/web/api/admin/sources/oauth/start", headers=A,
                    json={"provider": "drive", "name": "gd", "client_id": GCID, "client_secret": GSECRET})
    assert r.status_code == 200, r.text
    url = r.json()["auth_url"]
    assert url.startswith("https://accounts.google.com/") and "client_id=" + GCID in url and GSECRET not in url
    conf = service.settings.data_dir / "rclone" / "rclone.conf"
    cp = configparser.ConfigParser()
    cp.read(conf)
    assert dict(cp["gd"]) == {"type": "drive", "scope": "drive.readonly", "client_id": GCID, "client_secret": GSECRET}
    assert oct(conf.stat().st_mode & 0o777) == "0o600"
    assert GSECRET not in client.get("/web/api/admin/sources", headers=A).text
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []


def seed_conf(service, sections: dict):
    import configparser
    d = service.settings.data_dir / "rclone"
    d.mkdir(parents=True, exist_ok=True)
    cp = configparser.ConfigParser(interpolation=None)
    for n, o in sections.items():
        cp[n] = o
    with open(d / "rclone.conf", "w") as f:
        cp.write(f)
    (d / "rclone.conf").chmod(0o600)


@needs_rclone
def test_sign_in_again_starts_beside_the_saved_one(client, service, auth_port):
    """Change on a Google Drive sign-in: a new sign-in under another name; canceling it leaves the saved one."""
    tok = '{"access_token":"made-up-old","expiry":"2026-01-01T00:00:00Z"}'
    seed_conf(service, {"gd": {"type": "drive", "scope": "drive.readonly", "token": tok}})
    row = client.get("/web/api/admin/sources", headers=A).json()["remotes"][0]
    assert (row["edit"], row["provider"]) == ("oauth", "drive") and "made-up-old" not in str(row)
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "onedrive", "replace": "gd"})
    assert r.status_code == 400                                         # another service: no
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": "drive", "replace": "gd"})
    assert r.status_code == 200, r.text
    names = [x["name"] for x in client.get("/web/api/admin/sources", headers=A).json()["remotes"]]
    assert "gd" in names and len(names) == 2                            # the new sign-in waits beside it
    client.post("/web/api/admin/sources/oauth/cancel", headers=A)
    rem = client.get("/web/api/admin/sources", headers=A).json()["remotes"]
    assert [x["name"] for x in rem] == ["gd"] and rem[0]["connected"]


@needs_rclone
def test_adopt_makes_the_saved_connection_the_tested_one(service):
    """What a finished sign-in again (or a changed share link) does: the saved name gets the new options as
    rclone keeps them, old ones it no longer has are emptied, and the tested copy goes."""
    from chforecast import connect
    seed_conf(service, {
        "gd": {"type": "drive", "scope": "drive", "client_id": "made-up.apps.googleusercontent.com",
               "token": '{"access_token":"made-up-old"}'},
        "drive2": {"type": "drive", "scope": "drive.readonly", "token": '{"access_token":"made-up-new"}'}})
    rc = connect.Rclone(service.settings.data_dir)
    rc.adopt("gd", "drive2")
    sec = connect.conf_section(service.settings.data_dir, "gd")
    assert sec["token"] == '{"access_token":"made-up-new"}' and sec["scope"] == "drive.readonly"
    assert not sec.get("client_id")
    assert connect.conf_section(service.settings.data_dir, "drive2") is None
    assert connect.problem("gd", sec) is None                           # read-only now
    # another type: replaced whole
    seed_conf(service, {"publink": {"type": "webdav", "url": "https://c.example.com/x", "vendor": "other"},
                        "publink2": {"type": "http", "url": "https://c.example.com/y"}})
    rc.adopt("publink", "publink2")
    assert connect.conf_section(service.settings.data_dir, "publink") == {"type": "http", "url": "https://c.example.com/y"}
