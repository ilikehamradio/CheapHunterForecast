"""Only services where the user can give limited, cancellable access, and their own hardware (docs/sources.md, "Why
only these?"). Everything else is refused by the server itself, not just left out of the web app; and a connection
of a kind no longer supported, made before (or by hand), is paused with a plain reason until it's removed, or for a
Google Drive or OneDrive sign-in with more than read access, connected again read-only. Photos already on the server
stay. A fake rclone reads and writes rclone.conf like the real one; no provider or account is ever contacted."""
import configparser
import json
import sys
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import connect, providers
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
TOKEN = "tok-never-shown-61"
PW = "Pw-never-shown-71"

FAKE = r'''#!{python}
import configparser, json, os, sys
from pathlib import Path
d = Path({d!r}); conf = os.environ["RCLONE_CONFIG"]
args = sys.argv[1:]
with (d / "calls.jsonl").open("a") as f:
    f.write(json.dumps(args) + "\n")
cp = configparser.ConfigParser(interpolation=None, strict=False)
cp.read(conf)
if args[:2] == ["config", "dump"]:
    print(json.dumps({{s: dict(cp[s]) for s in cp.sections()}}))
elif args[:2] == ["config", "delete"]:
    cp.remove_section(args[2])
    with open(conf, "w") as f:
        cp.write(f)
elif args[0] == "lsjson":
    print(json.dumps([{{"Name": "feeder", "IsDir": True}}]))
else:
    sys.stderr.write("fake rclone: unexpected " + " ".join(args) + "\n"); sys.exit(2)
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    d = tmp_path / "fake-rclone"
    d.mkdir()
    exe = d / "rclone"
    exe.write_text(FAKE.format(python=sys.executable, d=str(d)))
    exe.chmod(0o755)
    real = connect.shutil.which
    monkeypatch.setattr(connect.shutil, "which", lambda n, *a, **k: str(exe) if n == "rclone" else real(n, *a, **k))

    class Fake:
        def calls(self, *prefix):
            log = d / "calls.jsonl"
            out = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
            return [c for c in out if c[:len(prefix)] == list(prefix)]
    return Fake()


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def write_conf(service, sections: dict):
    """rclone.conf as an older version of this server (or rclone config in a terminal) left it."""
    d = service.settings.data_dir / "rclone"
    d.mkdir(parents=True, exist_ok=True)
    cp = configparser.ConfigParser(interpolation=None)
    for name, opts in sections.items():
        cp[name] = opts
    with open(d / "rclone.conf", "w") as f:
        cp.write(f)
    return d / "rclone.conf"


# ---------------------------------------------------------------- what's offered
def test_the_list_is_only_the_supported_services(client, fake):
    out = client.get("/web/api/admin/sources", headers=A).json()
    assert {(c["kind"], c["key"]) for c in out["choices"]} == {
        ("form", "nextcloud"), ("form", "owncloud"), ("form", "webdav"), ("form", "sftp"), ("form", "smb"),
        ("form", "s3"), ("form", "b2"), ("oauth", "drive"), ("oauth", "onedrive"),
        ("here", "drive"), ("here", "sftp"), ("here", "sdcard")}
    assert set(out["oauth"]) == {"drive", "onedrive"} and set(out["providers"]) == {
        "nextcloud", "owncloud", "webdav", "sftp", "smb", "s3", "b2"}
    assert "catalog" not in out and "dedicated" not in out and "config" not in out
    assert out["groups"] == list(providers.GROUPS)
    assert {c["group"] for c in out["choices"]} == set(providers.GROUPS)
    for c in out["choices"]:
        if c["kind"] == "oauth":
            assert "Read-only" in c["blurb"] and "cancel this access" in c["revoke"]
    assert "Security" in out["revoke"]["drive"] and "third-party access" in out["revoke"]["drive"]
    assert "Privacy" in out["revoke"]["onedrive"] and "Apps and services" in out["revoke"]["onedrive"]


REMOVED = ["dropbox", "filen", "mega", "box", "pcloud", "koofr", "jottacloud", "yandex", "zoho", "seafile", "ftp",
           "azureblob", "google cloud storage", "hdfs", "pixeldrain", "internetarchive", "local", "alias", "crypt"]


@pytest.mark.parametrize("provider", REMOVED)
def test_removed_services_are_refused_by_the_server(client, fake, provider):
    r = client.post("/web/api/admin/sources/remotes", headers=A,
                    json={"provider": provider, "fields": {"user": "x", "pass": PW, "token": TOKEN}})
    assert r.status_code == 400 and "isn't supported" in r.text and "limited, cancellable access" in r.text
    assert PW not in r.text and TOKEN not in r.text
    r = client.post("/web/api/admin/sources/oauth/start", headers=A, json={"provider": provider})
    assert r.status_code == 400 and "isn't supported" in r.text
    assert fake.calls("config", "create") == []


def test_the_generated_forms_and_the_expert_box_are_gone(client, fake):
    """No route builds a form for, or saves, an arbitrary storage-engine service or a pasted config section."""
    from .conftest import api_routes
    paths = {p for _, p in api_routes(client.app)}
    assert "/web/api/admin/sources/remotes" in paths
    for gone in ("/web/api/admin/sources/form", "/web/api/admin/sources/config/start",
                 "/web/api/admin/sources/config/answer", "/web/api/admin/sources/config",
                 "/web/api/admin/sources/config/cancel", "/web/api/admin/sources/remotes/raw"):
        assert gone not in paths, gone
    for method, path, body in [
            ("get", "/web/api/admin/sources/form?type=pcloud", None),
            ("post", "/web/api/admin/sources/config/start", {"type": "pcloud", "fields": {}}),
            ("post", "/web/api/admin/sources/config/answer", {"value": "x"}),
            ("post", "/web/api/admin/sources/remotes/raw", {"config": f"[p]\ntype = pcloud\ntoken = {TOKEN}\n"})]:
        r = getattr(client, method)(path, headers=A, **({"json": body} if body is not None else {}))
        assert r.status_code in (404, 405), (path, r.status_code)
        assert TOKEN not in r.text
    assert fake.calls("config", "create") == []


# ---------------------------------------------------------------- read-only sign-ins: the scopes rclone is given
def test_read_only_scopes_match_rclones_own_names():
    """The values rclone v1.76.1 offers for read-only access (`rclone config providers`: drive's scope example
    "drive.readonly", onedrive's access_scopes example "Read only access to all resources")."""
    assert connect.OAUTH["drive"][1] == {"scope": "drive.readonly"}
    assert connect.OAUTH["onedrive"][1] == {"access_scopes": "Files.Read Files.Read.All Sites.Read.All offline_access"}
    for scopes in connect.OAUTH["onedrive"][1].values():
        assert "ReadWrite" not in scopes and "Write" not in scopes


@pytest.mark.parametrize("opts,action", [
    ({"type": "drive", "scope": "drive.readonly", "token": TOKEN}, None),
    ({"type": "drive", "scope": "drive", "token": TOKEN}, "reconnect"),
    ({"type": "drive", "token": TOKEN}, "reconnect"),                              # rclone's default: full access
    ({"type": "drive", "scope": "drive.file", "token": TOKEN}, "reconnect"),
    ({"type": "drive", "scope": "drive.readonly,drive", "token": TOKEN}, "reconnect"),
    ({"type": "onedrive", "access_scopes": "Files.Read Files.Read.All Sites.Read.All offline_access"}, None),
    ({"type": "onedrive", "token": TOKEN}, "reconnect"),                            # default: read and write
    ({"type": "onedrive", "access_scopes": "Files.Read Files.ReadWrite Files.Read.All Files.ReadWrite.All "
                                           "Sites.Read.All offline_access"}, "reconnect"),
    ({"type": "webdav", "vendor": "nextcloud", "url": "https://c.example.com/remote.php/dav/files/h/"}, None),
    ({"type": "sftp", "host": "nas", "shell_type": "none"}, None),
    ({"type": "sftp", "host": "nas", "ssh": "ssh -i key nas"}, "remove"),         # runs a program here
    ({"type": "webdav", "url": "https://d.example.com/", "bearer_token_command": "cat /x"}, "remove"),
    ({"type": "smb", "host": "nas"}, None), ({"type": "s3", "provider": "AWS"}, None), ({"type": "b2"}, None),
    ({"type": "dropbox", "token": TOKEN}, "remove"), ({"type": "pcloud", "token": TOKEN}, "remove"),
    ({"type": "ftp", "host": "nas", "pass": PW}, "remove"), ({"type": "seafile", "url": "https://s"}, "remove"),
    ({"type": "filen", "api_key": TOKEN}, "remove"), ({"type": "crypt", "remote": "x:y"}, "remove"),
    ({"type": "azureblob", "account": "a"}, "remove"),
])
def test_what_is_still_used(opts, action):
    p = connect.problem("cams", opts)
    assert (p or {}).get("action") == action, p
    if p:
        assert TOKEN not in json.dumps(p) and PW not in json.dumps(p)
        assert "Your photos already on this server stay" in p["message"]
        if action == "remove":
            assert "no longer supported because" in p["message"] and "Switch to one of" in p["message"]
        else:
            assert p["provider"] == opts["type"] and "needs reconnecting (read-only)" in p["message"]


def test_share_links_other_than_nextcloud_are_no_longer_used():
    assert connect.problem("publink", {"type": "webdav", "url": "https://c.example.com/public.php/dav/files/x/"}) is None
    for typ in ("s3", "azureblob", "google cloud storage", "pixeldrain", "internetarchive"):
        p = connect.problem("publink2", {"type": typ})
        assert p["action"] == "remove" and "only Nextcloud and ownCloud share links" in p["message"], typ
        assert p["message"].startswith("This shared link (")


# ---------------------------------------------------------------- an existing install with a removed service
def test_an_old_dropbox_source_is_paused_shown_and_removable(client, service, source, fake):
    source.add("feeder/a.jpg", datetime(2026, 11, 1, 6, 0))
    service.poll_once()
    assert service.work_once() == 1
    conf = write_conf(service, {"dropbox": {"type": "dropbox", "token": TOKEN},
                                "nas": {"type": "smb", "host": "nas.example.lan"}})
    service.update_settings({"source": "rclone:dropbox:Trailcams"})            # saved before the upgrade
    assert service.source.paused and service.source.describe() == "paused: no longer supported"
    service.poll_once()
    assert service.last_poll_error.startswith("Paused: Dropbox is no longer supported because")
    assert service.work_once() == 0 and fake.calls("lsjson") == []              # nothing is read from it
    st = client.get("/api/v1/status", headers=A).json()
    assert st["source_problem"]["service"] == "Dropbox" and st["source_problem"]["action"] == "remove"
    out = client.get("/web/api/admin/sources", headers=A)
    assert TOKEN not in out.text
    rows = {r["name"]: r for r in out.json()["remotes"]}
    assert rows["dropbox"]["problem"]["action"] == "remove" and "problem" not in rows["nas"]
    assert out.json()["source_problem"]["service"] == "Dropbox"
    # the server refuses to pick, list or test it again, whatever the web app shows
    r = client.put("/web/api/admin/settings", headers=A, json={"source": "rclone:dropbox:Other"})
    assert r.status_code == 400 and "no longer supported" in r.text
    assert client.get("/web/api/admin/sources/browse", headers=A, params={"remote": "dropbox"}).status_code == 400
    assert client.post("/web/api/admin/sources/test", headers=A, json={"source": "rclone:dropbox:"}).status_code == 400
    assert fake.calls("lsjson") == []
    # a supported one still can't be removed while in use; this one can, with one click
    assert client.delete("/web/api/admin/sources/remotes/dropbox", headers=A).status_code == 200
    text = conf.read_text()
    assert "[dropbox]" not in text and TOKEN not in text and "[nas]" in text
    st = client.get("/api/v1/status", headers=A).json()
    assert st["source_problem"] is None and "a connection that was removed" in st["source_text"]
    # the photos already processed stay
    assert service.reader().execute("SELECT COUNT(*) FROM photos WHERE status = 'done'").fetchone()[0] == 1


def test_a_supported_source_still_cant_be_removed_while_in_use(client, service, fake):
    write_conf(service, {"nas": {"type": "smb", "host": "nas.example.lan"}})
    service.update_settings({"source": "rclone:nas:photos"})
    assert not getattr(service.source, "paused", False)
    assert client.delete("/web/api/admin/sources/remotes/nas", headers=A).status_code == 409


def test_a_full_access_drive_needs_reconnecting_read_only(client, service, fake):
    conf = write_conf(service, {"gd": {"type": "drive", "scope": "drive", "token": TOKEN},
                                "gd2": {"type": "drive", "scope": "drive.readonly", "token": TOKEN + "2"}})
    service.update_settings({"source": "rclone:gd:Cams"})
    assert service.source.paused
    service.poll_once()
    assert "needs reconnecting (read-only)" in service.last_poll_error
    rows = {r["name"]: r for r in client.get("/web/api/admin/sources", headers=A).json()["remotes"]}
    assert rows["gd"]["problem"] == {**rows["gd"]["problem"], "action": "reconnect", "provider": "drive",
                                     "service": "Google Drive"}
    assert "problem" not in rows["gd2"] and rows["gd2"]["connected"]
    assert client.put("/web/api/admin/settings", headers=A, json={"source": "rclone:gd2:Cams"}).status_code == 200
    assert not getattr(service.source, "paused", False)
    assert client.delete("/web/api/admin/sources/remotes/gd", headers=A).status_code == 200
    assert TOKEN + "\n" not in conf.read_text() and "[gd]" not in conf.read_text()


def test_an_old_onedrive_with_write_access_needs_reconnecting(client, service, fake):
    write_conf(service, {"od": {"type": "onedrive", "token": TOKEN, "drive_type": "personal"}})
    service.update_settings({"source": "rclone:od:"})
    assert service.source.paused
    assert client.get("/api/v1/status", headers=A).json()["source_problem"]["provider"] == "onedrive"


def test_an_old_pasted_section_that_runs_a_program_is_paused(client, service, fake):
    write_conf(service, {"box1": {"type": "sftp", "host": "nas", "ssh": "ssh nas"}})
    service.update_settings({"source": "rclone:box1:"})
    assert service.source.paused
    assert "run a program on this server" in client.get("/api/v1/status", headers=A).json()["source_problem"]["message"]


def test_the_web_app_shows_the_notice_and_the_buttons(client):
    js = client.get("/static/app.js").text
    assert "ST.source_problem" in js and "SRC.source_problem" in js and "r.problem" in js
    assert "Remove its saved sign-in" in js and "Reconnect read-only" in js and "oarevoke" in js
