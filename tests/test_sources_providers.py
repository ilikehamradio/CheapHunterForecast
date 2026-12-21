"""Guided photo-source forms (Nextcloud, ownCloud, WebDAV, Seafile, SFTP, FTP, SMB, S3, B2, "Other") with a fake
rclone that records its exact command lines and writes an rclone.conf like the real one. No server or provider is
contacted: the SFTP host-key check is replaced by a fixed key. Real servers are in test_sources_live.py."""
import base64
import configparser
import json
import logging
import sys

import pytest
from fastapi.testclient import TestClient

from chforecast import connect, providers
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
PW = "Pw-never-shown-71"
SECRET = "S3cret-never-shown-42"
KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAAfakefakefake\n-----END OPENSSH PRIVATE KEY-----"
FP = "SHA256:fakefingerprintAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
HOSTKEY = {"algorithm": "ssh-ed25519", "key_type": "ssh-ed25519", "blob": "AAAAC3NzaC1lZDI1NTE5AAAAIFAKE",
           "fingerprint": FP, "addresses": ["192.168.1.20"]}

FAKE = r'''#!{python}
import base64, configparser, json, os, sys
from pathlib import Path
d = Path({d!r}); state = d / "remotes.json"
args = sys.argv[1:]
with (d / "calls.jsonl").open("a") as f:
    f.write(json.dumps(args) + "\n")
rem = json.loads(state.read_text()) if state.exists() else {{}}
PASSWORDS = {{"pass", "key_file_pass", "library_key"}}

def save():
    state.write_text(json.dumps(rem))
    cp = configparser.ConfigParser(interpolation=None)
    for n, o in rem.items():
        cp[n] = o
    with open(os.environ["RCLONE_CONFIG"], "w") as f:
        cp.write(f)

if args[:2] == ["config", "dump"]:
    print(json.dumps(rem))
elif args[:2] == ["config", "delete"]:
    rem.pop(args[2], None); save()
elif args[:2] == ["config", "providers"]:
    print(json.dumps([
        {{"Name": "pcloud", "Options": [{{"Name": "token", "Sensitive": True}}, {{"Name": "client_id"}},
                                       {{"Name": "client_secret", "Sensitive": True}}, {{"Name": "hostname"}}]}},
        {{"Name": "sftp", "Options": [{{"Name": "host"}}, {{"Name": "pass", "IsPassword": True}}, {{"Name": "ssh"}},
                                     {{"Name": "md5sum_command"}}]}},
        {{"Name": "crypt", "Options": [{{"Name": "remote"}}, {{"Name": "password", "IsPassword": True}}]}},
        {{"Name": "local", "Options": []}}, {{"Name": "alias", "Options": [{{"Name": "remote"}}]}}]))
elif args[:2] == ["config", "create"]:
    flags = [a for a in args if a.startswith("--")]
    rest = [a for a in args[4:] if not a.startswith("--")]
    opts = dict(zip(rest[::2], rest[1::2]))
    if "--obscure" in flags:
        opts = {{k: ("obs:" + base64.b64encode(v.encode()).decode() if k in PASSWORDS else v) for k, v in opts.items()}}
    if (d / "refuse").exists():
        print(json.dumps({{"State": "", "Option": None, "Error": "bad value " + rest[-1], "Result": ""}}))
        sys.exit(0)
    rem[args[2]] = {{"type": args[3], **opts}}; save()
    print(json.dumps({{"State": "", "Option": None, "Error": "", "Result": ""}}))
elif args[0] == "lsjson":
    target = args[-1]
    if (d / "down").exists():
        o = rem.get(target.split(":")[0], {{}})
        sys.stderr.write("NOTICE: retrying\nCRITICAL: Failed to create file system for %r: dial https://u:%s@x/: "
                         "401 Unauthorized pass = %s\n" % (target, o.get("pass", ""), o.get("pass", "")))
        sys.exit(1)
    print(json.dumps([{{"Name": "feeder", "IsDir": True}}, {{"Name": "creek", "IsDir": True}},
                      {{"Name": "a.jpg", "IsDir": False}}]))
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
    scans = []
    monkeypatch.setattr(connect.hostkey, "scan", lambda h, p=22, timeout=10: scans.append((h, p)) or dict(HOSTKEY))

    class Fake:
        dir = d

        def calls(self, *prefix):
            log = d / "calls.jsonl"
            out = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
            return [c for c in out if c[:len(prefix)] == list(prefix)]

        def creates(self):
            return self.calls("config", "create")
    f = Fake()
    f.scans = scans
    return f


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def add(client, provider, fields, name=None):
    return client.post("/web/api/admin/sources/remotes", headers=A,
                       json={"provider": provider, "name": name or provider, "fields": fields})


def conf(service):
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(service.settings.data_dir / "rclone" / "rclone.conf")
    return cp


# ---------------------------------------------------------------- each provider's exact rclone command line
CASES = [
    ("nextcloud", {"url": "https://cloud.example.com/remote.php/dav/files/hunter/", "user": "hunter", "pass": PW},
     ["url", "https://cloud.example.com/remote.php/dav/files/hunter/", "vendor", "nextcloud", "user", "hunter",
      "pass", PW], ""),
    ("owncloud", {"url": "https://oc.example.com/remote.php/webdav/", "user": "hunter", "pass": PW},
     ["url", "https://oc.example.com/remote.php/webdav/", "vendor", "owncloud", "user", "hunter", "pass", PW], ""),
    ("webdav", {"url": "https://dav.example.com/x/", "bearer_token": SECRET},
     ["url", "https://dav.example.com/x/", "vendor", "other", "bearer_token", SECRET], ""),
    ("seafile", {"url": "https://sf.example.com", "user": "h@example.com", "pass": PW, "library": "Trail cams",
                 "library_key": SECRET},
     ["url", "https://sf.example.com", "user", "h@example.com", "pass", PW, "library", "Trail cams",
      "library_key", SECRET], ""),
    ("ftp", {"host": "nas.example.lan", "user": "cam", "pass": PW},
     ["host", "nas.example.lan", "user", "cam", "pass", PW, "explicit_tls", "true"], ""),
    ("ftp", {"host": "192.168.1.20", "port": "990", "user": "cam", "pass": PW, "security": "implicit",
             "no_check_certificate": True},
     ["host", "192.168.1.20", "user", "cam", "pass", PW, "port", "990", "tls", "true", "no_check_certificate",
      "true"], ""),
    ("smb", {"host": "nas.example.lan", "share": "photos", "user": "cam", "pass": PW, "domain": "WORKGROUP"},
     ["host", "nas.example.lan", "user", "cam", "pass", PW, "domain", "WORKGROUP"], "photos"),
    ("s3", {"provider": "Cloudflare", "endpoint": "https://acct.r2.cloudflarestorage.com", "region": "auto",
            "access_key_id": "AKIDFAKE", "secret_access_key": SECRET, "bucket": "trailcam"},
     ["provider", "Cloudflare", "env_auth", "false", "access_key_id", "AKIDFAKE", "secret_access_key", SECRET,
      "endpoint", "https://acct.r2.cloudflarestorage.com", "region", "auto", "no_check_bucket", "true"], "trailcam"),
    ("s3", {"provider": "AWS", "region": "us-east-1", "access_key_id": "AKIDFAKE", "secret_access_key": SECRET},
     ["provider", "AWS", "env_auth", "false", "access_key_id", "AKIDFAKE", "secret_access_key", SECRET, "region",
      "us-east-1", "no_check_bucket", "true"], ""),
    ("s3", {"provider": "Minio", "endpoint": "minio.example.lan:9000", "access_key_id": "AKIDFAKE",
            "secret_access_key": SECRET},
     ["provider", "Minio", "env_auth", "false", "access_key_id", "AKIDFAKE", "secret_access_key", SECRET,
      "endpoint", "minio.example.lan:9000", "no_check_bucket", "true"], ""),
    ("b2", {"account": "0012fake", "key": SECRET, "bucket": "cams"}, ["account", "0012fake", "key", SECRET], "cams"),
]


@pytest.mark.parametrize("provider,fields,opts,start", CASES, ids=[f"{c[0]}-{i}" for i, c in enumerate(CASES)])
def test_each_provider_makes_this_rclone_remote(client, service, fake, provider, fields, opts, start, caplog):
    caplog.set_level(logging.DEBUG)
    r = add(client, provider, fields)
    assert r.status_code == 200, r.text
    typ = providers.PROVIDERS[provider].type
    assert fake.creates() == [["config", "create", provider, typ, "--non-interactive", "--obscure", "--", *opts]]
    assert r.json() == {"name": provider, "start": start,
                        "listing": {"path": start, "dirs": ["creek", "feeder"], "jpgs": 1}}
    ls = fake.calls("lsjson")[-1]
    assert ls[-1] == f"{provider}:{start}" and "--contimeout" in ls        # the connection test, with time limits
    # passwords are stored obscured, the way rclone does; nothing secret comes back
    stored = dict(conf(service)[provider])
    if "pass" in stored:
        assert stored["pass"] == "obs:" + base64.b64encode(PW.encode()).decode()
    out = client.get("/web/api/admin/sources", headers=A)
    for v in (PW, SECRET, stored.get("pass", PW)):
        assert v not in out.text and v not in r.text
    rem = out.json()["remotes"]
    assert rem[0]["name"] == provider and rem[0]["secret_set"] is True and rem[0]["type"] == typ
    assert not any(PW in rec.getMessage() or SECRET in rec.getMessage() for rec in caplog.records)
    f = service.settings.data_dir / "rclone" / "rclone.conf"
    assert oct(f.stat().st_mode & 0o777) == "0o600"


def test_remote_list_shows_where_not_secrets(client, fake):
    add(client, "nextcloud", {"url": "https://cloud.example.com/remote.php/dav/files/h/", "user": "h", "pass": PW})
    add(client, "smb", {"host": "192.168.1.20", "user": "cam", "pass": PW, "port": "4455"})
    rem = {r["name"]: r for r in client.get("/web/api/admin/sources", headers=A).json()["remotes"]}
    assert rem["nextcloud"]["label"] == "Nextcloud"
    assert rem["nextcloud"]["detail"] == "https://cloud.example.com/remote.php/dav/files/h/"
    assert rem["smb"]["detail"] == "cam@192.168.1.20:4455"


# ---------------------------------------------------------------- SFTP: confirmed trust on first use
def test_sftp_password_with_confirmed_host_key(client, service, fake):
    r = client.post("/web/api/admin/sources/sftp/hostkey", headers=A, json={"host": "nas.example.lan", "port": 2222})
    assert r.json() == {"host": "nas.example.lan", "port": 2222, "fingerprint": FP, "key_type": "ssh-ed25519"}
    r = add(client, "sftp", {"host": "nas.example.lan", "port": "2222", "user": "cam", "pass": PW,
                             "host_key_fingerprint": FP})
    assert r.status_code == 200, r.text
    assert fake.scans == [("nas.example.lan", 2222)] * 2                # checked again when saving
    assert fake.creates() == [["config", "create", "sftp", "sftp", "--non-interactive", "--obscure", "--", "host", "nas.example.lan", "user", "cam",
                               "port", "2222", "pass", PW, "shell_type", "none", "disable_hashcheck", "true",
                               "known_hosts_file", "${RCLONE_CONFIG_DIR}/ssh/sftp.known_hosts",
                               "host_key_algorithms", "ssh-ed25519"]]
    kh = service.settings.data_dir / "rclone" / "ssh" / "sftp.known_hosts"
    assert kh.read_text() == ("[nas.example.lan]:2222,[192.168.1.20]:2222 ssh-ed25519 "
                              "AAAAC3NzaC1lZDI1NTE5AAAAIFAKE\n")
    assert oct(kh.stat().st_mode & 0o777) == "0o600" and oct(kh.parent.stat().st_mode & 0o777) == "0o700"


def test_sftp_needs_the_confirmed_fingerprint(client, fake):
    base = {"host": "nas.example.lan", "user": "cam", "pass": PW}
    r = add(client, "sftp", base)
    assert r.status_code == 400 and "fingerprint" in r.json()["detail"]
    r = add(client, "sftp", {**base, "host_key_fingerprint": "SHA256:somethingelse"})
    assert r.status_code == 400 and "changed since you checked" in r.json()["detail"]
    assert fake.creates() == [] and client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []


def test_sftp_private_key_goes_to_a_0600_file_never_back(client, service, fake):
    r = add(client, "sftp", {"host": "10.0.0.5", "user": "cam", "key_pem": KEY.replace("\n", "\r\n") + "\r\n",
                             "key_file_pass": SECRET, "host_key_fingerprint": FP}, name="nas")
    assert r.status_code == 200, r.text
    key = service.settings.data_dir / "rclone" / "ssh" / "nas.key"
    assert key.read_text() == KEY + "\n" and oct(key.stat().st_mode & 0o777) == "0o600"
    create = fake.creates()[0]
    assert "key_file" in create and create[create.index("key_file") + 1] == "${RCLONE_CONFIG_DIR}/ssh/nas.key"
    assert "b3BlbnNzaC1rZXkt" not in json.dumps(create)          # the key itself is never on a command line
    out = client.get("/web/api/admin/sources", headers=A)
    assert "b3BlbnNzaC1rZXkt" not in out.text and SECRET not in out.text and "nas.key" not in out.text
    assert out.json()["remotes"][0]["secret_set"] is True
    # removing the remote removes its key and known_hosts too
    assert client.delete("/web/api/admin/sources/remotes/nas", headers=A).status_code == 200
    assert not key.exists() and not (key.parent / "nas.known_hosts").exists()


@pytest.mark.parametrize("fields,msg", [
    ({"host": "nas", "user": "cam"}, "password or a private key"),
    ({"host": "nas", "user": "cam", "key_pem": "ssh-ed25519 AAAA... me@pc"}, "whole private key"),
    ({"host": "nas", "user": "cam", "key_pem": "PuTTY-User-Key-File-3: ssh-ed25519"}, "PuTTY"),
    ({"host": "nas", "user": "cam", "pass": PW, "key_file_pass": SECRET}, "needs a private key"),
    ({"host": "sftp://nas/x", "user": "cam", "pass": PW}, "without ftp://"),
    ({"host": "nas", "port": "70000", "user": "cam", "pass": PW}, "1 to 65535"),
    ({"host": "nas", "user": "", "pass": PW}, "User name is needed"),
])
def test_sftp_form_errors(client, fake, fields, msg):
    r = add(client, "sftp", {**fields, "host_key_fingerprint": FP})
    assert r.status_code == 400 and msg in r.json()["detail"], r.text
    assert PW not in r.text and SECRET not in r.text and fake.creates() == []


def test_host_key_endpoint_checks_the_address(client, fake):
    r = client.post("/web/api/admin/sources/sftp/hostkey", headers=A, json={"host": "a b", "port": 22})
    assert r.status_code == 400 and fake.scans == []


# ---------------------------------------------------------------- unencrypted: warned, scaled, and only when ticked
@pytest.mark.parametrize("provider,fields,level", [
    ("ftp", {"host": "192.168.1.20", "user": "cam", "pass": PW, "security": "none"}, "lan"),
    ("ftp", {"host": "ftp.example.com", "user": "cam", "pass": PW, "security": "none"}, "public"),
    ("nextcloud", {"url": "http://10.0.0.2/remote.php/dav/files/h/", "user": "h", "pass": PW}, "lan"),
    ("webdav", {"url": "http://dav.example.com/", "user": "h", "pass": PW}, "public"),
    ("seafile", {"url": "http://203.0.113.9", "user": "h", "pass": PW}, "public"),
    ("s3", {"endpoint": "http://127.0.0.1:9000", "access_key_id": "AK", "secret_access_key": SECRET}, "lan"),
])
def test_plain_transport_needs_the_scaled_warning_ticked(client, fake, provider, fields, level):
    r = add(client, provider, fields)
    kind = "ftp" if provider == "ftp" else "http"
    assert r.status_code == 400 and r.json()["detail"] == providers.PLAIN[(kind, level)] + providers.PLAIN_ACK
    assert fake.creates() == []
    host = fields.get("host") or fields.get("url") or fields["endpoint"]
    from urllib.parse import urlsplit
    h = urlsplit(host).hostname if "://" in host else host
    w = client.get("/web/api/admin/sources/plain-warning", headers=A, params={"host": h, "kind": kind}).json()
    assert w["level"] == level
    r = add(client, provider, {**fields, "plain_ok": True})
    assert r.status_code == 200, r.text
    if provider == "ftp":
        assert "explicit_tls" not in fake.creates()[0] and "tls" not in fake.creates()[0]


def test_public_warning_is_stronger():
    assert "across the internet" in providers.plain_warning("ftp", "ftp.example.com")["warning"]
    assert "home network" in providers.plain_warning("ftp", "192.168.0.9")["warning"]


# ---------------------------------------------------------------- validation, never echoing a secret
@pytest.mark.parametrize("provider,fields,msg", [
    ("nextcloud", {"url": "cloud.example.com", "user": "h", "pass": PW}, "start it with https://"),
    ("nextcloud", {"url": f"https://h:{PW}@cloud.example.com/", "user": "h", "pass": PW}, "leave the user name"),
    ("nextcloud", {"url": "https://c.example.com/remote.php/dav/files/h/", "pass": PW}, "User name is needed"),
    ("nextcloud", {"url": "https://c.example.com/remote.php/dav/files/h/", "user": "h"}, "App password is needed"),
    ("nextcloud", {"url": "https://c.example.com/remote.php/webdav/", "user": "h", "pass": PW}, "/dav/files/USER/"),
    ("webdav", {"url": "https://d.example.com/", "pass": PW, "bearer_token": SECRET}, "not both"),
    ("seafile", {"url": "https://s.example.com", "user": "h"}, "or an API token"),
    ("seafile", {"url": "https://s.example.com", "auth_token": SECRET, "library_key": PW}, "needs that library"),
    ("ftp", {"host": "nas", "user": "cam", "pass": PW, "security": "sometimes"}, "explicit, implicit or none"),
    ("ftp", {"host": "nas", "user": "cam", "pass": PW + "\nssh = /bin/sh"}, "no line breaks"),
    ("smb", {"host": "nas", "share": "a/b"}, "without slashes"),
    ("s3", {"provider": "Wasabi", "access_key_id": "AK", "secret_access_key": SECRET}, "Storage address is needed"),
    ("s3", {"provider": "Nope", "endpoint": "x.example.com", "access_key_id": "AK", "secret_access_key": SECRET},
     "choose one"),
    ("b2", {"account": "1", "key": ["not", "text"]}, "expected text"),
    ("nosuch", {}, "unknown provider"),
])
def test_form_errors_are_400_and_quote_no_secret(client, fake, provider, fields, msg):
    r = add(client, provider, fields)
    assert r.status_code == 400 and msg in r.json()["detail"], r.text
    assert PW not in r.text and SECRET not in r.text
    assert fake.creates() == []


def test_malformed_requests_are_400_without_the_input(client, fake):
    for body in [{"provider": "ftp", "name": "x", "fields": PW}, {"provider": "ftp", "name": ["x"], "fields": {}},
                 {"provider": "ftp", "fields": {"pass": PW}}]:
        r = client.post("/web/api/admin/sources/remotes", headers=A, json=body)
        assert r.status_code == 400 and PW not in r.text, r.text
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A, json={"config": {"pass": PW}})
    assert r.status_code == 400 and PW not in r.text
    r = client.post("/web/api/admin/sources/oauth/start", headers=A,
                    json={"provider": "drive", "name": "gd", "client_secret": {"x": PW}})
    assert r.status_code == 400 and PW not in r.text
    # elsewhere FastAPI's usual 422 stays
    assert client.put("/web/api/admin/settings", headers=A, json={"poll_minutes": 0}).status_code == 422


def test_existing_name_is_refused(client, fake):
    assert add(client, "b2", {"account": "1", "key": SECRET}, name="cams").status_code == 200
    r = add(client, "b2", {"account": "2", "key": SECRET}, name="cams")
    assert r.status_code == 400 and "already exists" in r.text and len(fake.creates()) == 1
    assert add(client, "b2", {"account": "1", "key": SECRET}, name="bad name").status_code == 400


# ---------------------------------------------------------------- a failed connection test keeps nothing, says nothing
def test_failed_connection_test_removes_the_remote_and_scrubs(client, service, fake, caplog):
    caplog.set_level(logging.DEBUG)
    (fake.dir / "down").touch()
    r = add(client, "nextcloud", {"url": "https://c.example.com/remote.php/dav/files/h/", "user": "h", "pass": PW})
    assert r.status_code == 400, r.text
    d = r.json()["detail"]
    assert d.startswith("Couldn't connect: the service said no to the user name or password")
    obscured = "obs:" + base64.b64encode(PW.encode()).decode()
    assert PW not in r.text and obscured not in r.text and "rclone" not in d and "401" not in d
    assert any("***" in rec.getMessage() for rec in caplog.records)      # the raw line, scrubbed, in the log only
    assert fake.calls("config", "delete") == [["config", "delete", "nextcloud"]]
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []
    assert not any(PW in rec.getMessage() or obscured in rec.getMessage() for rec in caplog.records)


def test_rclone_refusing_an_option_is_an_error_without_the_secret(client, fake, caplog):
    caplog.set_level(logging.DEBUG)
    (fake.dir / "refuse").touch()
    r = add(client, "b2", {"account": "1", "key": SECRET})
    assert r.status_code == 400 and SECRET not in r.text and "Couldn't connect" in r.text
    assert not any(SECRET in rec.getMessage() for rec in caplog.records)


def test_scrub_knows_the_new_secret_names():
    s = connect.scrub
    for k in ("key_file_pass", "library_key", "auth_token", "bearer_token", "secret_access_key"):
        assert s(f"{k} = abc123") == f"{k} = ***"
    assert s("dial https://hunter:hunter2@dav.example.com/x") == "dial https://***@dav.example.com/x"


def test_source_errors_are_scrubbed_too(tmp_path, fake, caplog):
    """The poller's RcloneSource error (shown in the web app) leaves out what's in rclone.conf."""
    from chforecast.sources import RcloneSource
    rc = connect.Rclone(tmp_path)
    rc._create("nc", "webdav", {"url": "https://c.example.com/", "user": "h", "pass": PW})
    (fake.dir / "down").touch()
    src = RcloneSource("nc:", rc.conf)
    src.env["PATH"] = str(fake.dir)
    with pytest.raises(RuntimeError) as e:
        src.list()
    obscured = "obs:" + base64.b64encode(PW.encode()).decode()
    assert obscured not in str(e.value) and str(e.value).startswith("couldn't list the photos: the service said no")
    logged = " ".join(rec.getMessage() for rec in caplog.records)
    assert obscured not in logged and PW not in logged


# ---------------------------------------------------------------- "Other": a pasted rclone section
PCLOUD = """[mypcloud]
type = pcloud
hostname = eapi.pcloud.com
token = {"access_token":"tok-never-shown","token_type":"bearer","expiry":"0001-01-01T00:00:00Z"}
"""


def test_raw_section_is_checked_against_rclone_and_stored(client, service, fake):
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A, json={"config": PCLOUD})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "mypcloud" and "tok-never-shown" not in r.text
    create = fake.creates()[0]
    assert create[:6] == ["config", "create", "mypcloud", "pcloud", "--non-interactive", "--"]
    assert "--obscure" not in create          # pasted passwords may already be obscured: rclone tells
    out = client.get("/web/api/admin/sources", headers=A)
    assert "tok-never-shown" not in out.text and out.json()["remotes"][0]["secret_set"] is True
    # a name typed in the form wins over the pasted one
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A, json={"name": "pc2", "config": PCLOUD})
    assert r.json()["name"] == "pc2"


@pytest.mark.parametrize("text,msg", [
    ("hostname = x", "needs a `type"),
    ("type = nosuch", "no backend called"),
    ("type = local", "isn't allowed"),
    ("type = alias\nremote = /data", "isn't allowed"),
    ("type = sftp\nhost = x\nssh = /bin/sh -c id", "runs a program"),
    ("type = sftp\nhost = x\nmd5sum_command = id", "runs a program"),
    ("type = pcloud\ntoken = tok-never-shown\nbogus = 1", "no option called"),
    ("type = crypt\nremote = /etc\npassword = tok-never-shown", "another remote"),
    ("type = pcloud\n[second]\ntype = pcloud", "one section only"),
    ("type = pcloud\nnot an option line", "isn't `option = value`"),
    ("type = pcloud\ntoken = a\ntoken = tok-never-shown", "given twice"),
])
def test_raw_section_errors(client, fake, text, msg):
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A, json={"name": "x", "config": text})
    assert r.status_code == 400 and msg in r.json()["detail"], r.text
    assert "tok-never-shown" not in r.text and fake.creates() == []


def test_raw_crypt_over_another_remote_is_fine(client, fake):
    add(client, "b2", {"account": "1", "key": SECRET}, name="cloud")
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A,
                    json={"name": "enc", "config": "type = crypt\nremote = cloud:cams\npassword = obscuredvalue"})
    assert r.status_code == 200, r.text


def test_sources_lists_every_form_without_values(client, fake):
    out = client.get("/web/api/admin/sources", headers=A).json()
    assert set(out["providers"]) == {"nextcloud", "owncloud", "webdav", "seafile", "sftp", "ftp", "smb", "s3", "b2"}
    assert out["providers"]["sftp"]["hostkey"] is True and out["providers"]["ftp"]["plain"] == "ftp"
    pw = [f for f in out["providers"]["nextcloud"]["fields"] if f["name"] == "pass"][0]
    assert pw["secret"] is True and pw["kind"] == "password"
    assert "keyed" not in out
