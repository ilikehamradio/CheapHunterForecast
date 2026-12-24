"""“Paste a share link”: Nextcloud and ownCloud share links only. A fake rclone plays the engine: it records its
command lines and answers like a Nextcloud share's WebDAV endpoints. Any other link is refused before anything is
contacted. No provider or account is ever contacted (conftest.no_internet also blocks it)."""
import base64
import json
import logging
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import connect, sharelink
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
PW = "Pw-never-shown-71"
LINKPW = "link-Pw-never-shown-55"
NC = "https://cloud.example.com/s/AbCdEf12345"

FAKE = r'''#!{python}
import base64, configparser, json, os, sys
from pathlib import Path
d = Path({d!r}); state = d / "remotes.json"
args = sys.argv[1:]
with (d / "calls.jsonl").open("a") as f:
    f.write(json.dumps(args) + "\n")
rem = json.loads(state.read_text()) if state.exists() else {{}}

def save():
    state.write_text(json.dumps(rem))
    cp = configparser.ConfigParser(interpolation=None)
    for n, o in rem.items():
        cp[n] = o
    with open(os.environ["RCLONE_CONFIG"], "w") as f:
        cp.write(f)

def obscure(o):
    return {{k: ("obs:" + base64.b64encode(v.encode()).decode() if k == "pass" else v) for k, v in o.items()}}

def out():
    print(json.dumps({{"State": "", "Option": None, "Error": "", "Result": ""}}))

if args[:2] == ["config", "dump"]:
    print(json.dumps(rem))
elif args[:2] == ["config", "delete"]:
    rem.pop(args[2], None); save()
elif args[:2] in (["config", "create"], ["config", "update"]):
    start = 4 if args[1] == "create" else 3
    rest = [a for a in args[start:] if not a.startswith("--")]
    opts = dict(zip(rest[::2], rest[1::2]))
    if "--obscure" in args:
        opts = obscure(opts)
    if args[1] == "create":
        rem[args[2]] = {{"type": args[3], **opts}}
    else:
        rem[args[2]].update(opts)
    save(); out()
elif args[0] == "lsjson":
    name = args[-1].split(":")[0]
    o = rem.get(name, {{}})
    url = o.get("url", "")
    need = (d / "linkpw").read_text() if (d / "linkpw").exists() else ""
    if o.get("type") == "webdav":
        newstyle_ok = (d / "newstyle").exists()
        if ("/public.php/dav/files/" in url) != newstyle_ok:
            sys.stderr.write("ERROR : %s: 404 Not Found\n" % url); sys.exit(1)
        given = base64.b64decode(o.get("pass", "obs:")[4:]).decode() if o.get("pass") else ""
        if need and given != need:
            sys.stderr.write("ERROR : %s: 401 Unauthorized pass=%s\n" % (url, o.get("pass", ""))); sys.exit(1)
    print(json.dumps([{{"Name": "feeder", "IsDir": True}}, {{"Name": "creek", "IsDir": True}},
                      {{"Name": "a.jpg", "IsDir": False}}]))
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
        dir = d

        def calls(self, *prefix):
            log = d / "calls.jsonl"
            out = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
            return [c for c in out if c[:len(prefix)] == list(prefix)]

        def remotes(self):
            s = d / "remotes.json"
            return json.loads(s.read_text()) if s.exists() else {}
    return Fake()


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def everything_said(client, *responses) -> str:
    return " ".join(r.text for r in responses) + client.get("/web/api/admin/sources", headers=A).text


# ---------------------------------------------------------------- share links: what each link is
@pytest.mark.parametrize("url,kind", [
    (NC, "nextcloud"), ("https://example.com/nextcloud/index.php/s/AbCdEf12345", "nextcloud"),
    ("https://cloud.example.com/s/AbCdEf12345?path=%2FCams", "nextcloud"),
    ("http://192.168.1.20/s/AbCdEf12345", "nextcloud"),
])
def test_readable_links(url, kind):
    c = sharelink.classify(url)
    assert c["ok"] and c["kind"] == kind
    assert url not in json.dumps(c)                                 # the link is never echoed


@pytest.mark.parametrize("url,service,offer", [
    ("https://drive.google.com/drive/folders/1AbCdEf", "Google Drive", ("oauth", "drive")),
    ("https://1drv.ms/f/s!AbCd", "OneDrive", ("oauth", "onedrive")),
    ("https://contoso.sharepoint.com/:f:/g/abc", "OneDrive", ("oauth", "onedrive")),
    ("https://gofile.me/7AbCd/xyz", "Synology", ("form", "smb")),
    ("https://my-cams.s3.us-west-2.amazonaws.com/feeder/", "Amazon S3", ("form", "s3")),
    ("https://s3.amazonaws.com/my-cams/feeder", "Amazon S3", ("form", "s3")),
])
def test_links_with_a_supported_way_in_instead(url, service, offer):
    c = sharelink.classify(url)
    assert not c["ok"] and c["service"] == service
    assert (c["offer"]["kind"], c["offer"]["key"]) == offer
    assert url not in json.dumps(c) and "rclone" not in c["message"]
    if offer[0] == "oauth":
        assert "read-only" in c["message"] and "cancel" in c["message"]
    with pytest.raises(sharelink.LinkError):
        sharelink.candidates(url)


# Every link this server no longer reads (or never did): refused with the reason and what works instead.
UNSUPPORTED = [
    ("https://www.dropbox.com/scl/fo/abc/xyz?rlkey=1", "Dropbox"), ("https://mega.nz/folder/AbCd#key", "MEGA"),
    ("https://app.box.com/s/abcdef", "Box"), ("https://u.pcloud.link/publink/show?code=XZ", "pCloud"),
    ("https://disk.yandex.ru/d/AbCd", "Yandex Disk"), ("https://www.jottacloud.com/s/abcdef", "Jottacloud"),
    ("https://k00.fr/abcdef", "Koofr"), ("https://workdrive.zoho.com/folder/abc", "Zoho WorkDrive"),
    ("https://app.filen.io/#/d/0a1b2c3d-0000-4000-8000-000000000000%23fakekey", "Filen"),
    ("https://acct.blob.core.windows.net/trailcams?sv=2024-01-01&sr=c&sp=rl&sig=abc%2Fdef", "Azure storage"),
    ("https://acct.blob.core.windows.net/trailcams/2026", "Azure storage"),
    ("https://storage.googleapis.com/my-cams/feeder", "Google Cloud Storage"),
    ("https://console.cloud.google.com/storage/browser/my-cams", "Google Cloud Storage"),
    ("https://pixeldrain.com/d/abcd1234", "Pixeldrain"), ("https://archive.org/details/trailcam-2026", "Internet Archive"),
    ("https://photos.google.com/share/AbCd", "Google Photos"), ("https://www.icloud.com/iclouddrive/0AbCd#Cams", "iCloud"),
    ("https://drive.proton.me/urls/ABCDEF#xyz", "Proton Drive"), ("https://wetransfer.com/downloads/abc", ""),
    ("https://seafile.example.com/d/0123456789abcdef/", ""),
]


@pytest.mark.parametrize("url,service", UNSUPPORTED)
def test_unsupported_links_say_why_and_what_works(url, service):
    c = sharelink.classify(url)
    assert not c["ok"] and c["offer"] is None and c["service"] == service
    assert c["kind"] == ("unknown" if "seafile" in url else "unsupported")
    assert "limited, cancelable access" in c["message"] and "Nextcloud or ownCloud" in c["message"]
    assert url not in json.dumps(c) and "rclone" not in c["message"]
    with pytest.raises(sharelink.LinkError):
        sharelink.candidates(url)


def test_broken_links():
    for bad in ["", "ftp://x/s/AbCdEf12345", "https://u:p@cloud.example.com/s/AbCdEf12345", "cloud.example.com/s/x",
                "https://cloud.example.com/s/Ab Cd", "https://x/" + "a" * 3000, 42]:
        with pytest.raises(sharelink.LinkError) as e:
            sharelink.classify(bad)
        assert "u:p" not in str(e.value)


def test_nextcloud_candidates_current_first_then_legacy():
    new, old = sharelink.candidates("https://example.com/nc/index.php/s/AbCdEf12345?path=%2FCams%2Ffeeder")
    assert new.opts == {"url": "https://example.com/nc/public.php/dav/files/AbCdEf12345/", "vendor": "other"}
    assert old.opts == {"url": "https://example.com/nc/public.php/webdav/", "vendor": "other", "user": "AbCdEf12345"}
    assert new.start == old.start == "Cams/feeder"
    new, old = sharelink.candidates(NC, LINKPW)
    assert new.opts["user"] == "anonymous" and new.opts["pass"] == LINKPW
    assert old.opts["user"] == "AbCdEf12345" and old.opts["pass"] == LINKPW
    assert LINKPW in new.secrets and "AbCdEf12345" in new.secrets and NC in new.secrets
    with pytest.raises(sharelink.LinkError):
        sharelink.candidates("https://cloud.example.com/s/AbCdEf12345?path=/../..")


def test_link_scrubbing():
    secrets = connect.conf_secrets
    text = "[publink]\ntype = webdav\nurl = https://c.example.com/public.php/dav/files/AbCdEf12345/\n" \
           "user = anonymous\npass = obs:xyz\n\n[nc]\ntype = webdav\nurl = https://c.example.com/remote.php/\n"
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as f:
        f.write(text)
    got = secrets(Path(f.name))
    assert "https://c.example.com/public.php/dav/files/AbCdEf12345/" in got and "obs:xyz" in got
    assert "anonymous" not in got and "https://c.example.com/remote.php/" not in got
    msg = connect.scrub("GET https://c.example.com/public.php/dav/files/AbCdEf12345/: 404", got)
    assert "AbCdEf12345" not in msg


# ---------------------------------------------------------------- share links through the API, with the warning
def add_link(client, url=NC, password="", accept=True, version=None, **kw):
    return client.post("/web/api/admin/sources/sharelink", headers=A, json={
        "url": url, "password": password, "accept": accept,
        "disclaimer_version": sharelink.DISCLAIMER_VERSION if version is None else version, **kw})


def test_link_needs_the_warning_accepted(client, fake):
    for kw in ({"accept": False}, {"version": sharelink.DISCLAIMER_VERSION - 1}, {"version": 999}):
        r = add_link(client, **kw)
        assert r.status_code == 400 and "accept" in r.text and NC not in r.text
    r = client.post("/web/api/admin/sources/sharelink", headers=A, json={"url": NC})
    assert r.status_code == 400
    assert fake.calls("config", "create") == []


def test_link_check_says_what_it_is_without_echoing(client, fake):
    r = client.post("/web/api/admin/sources/sharelink/check", headers=A, json={"url": NC})
    assert r.status_code == 200 and r.json()["kind"] == "nextcloud" and r.json()["password"] is True
    assert "AbCdEf12345" not in r.text
    r = client.post("/web/api/admin/sources/sharelink/check", headers=A,
                    json={"url": "https://drive.google.com/drive/folders/SECRETID"})
    assert r.json()["kind"] == "signin" and r.json()["offer"] == {"kind": "oauth", "key": "drive"}
    assert "SECRETID" not in r.text
    assert fake.calls() == []                                       # checking a link contacts nothing


def test_nextcloud_link_new_style_end_to_end_with_the_warning_recorded(client, service, fake):
    (fake.dir / "newstyle").touch()
    r = add_link(client)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == "publink" and out["kind"] == "nextcloud" and out["host"] == "cloud.example.com"
    assert "AbCdEf12345" not in r.text and NC not in r.text
    assert fake.remotes()["publink"]["url"] == "https://cloud.example.com/public.php/dav/files/AbCdEf12345/"
    ack = service.link_ack("publink")
    assert ack["version"] == sharelink.DISCLAIMER_VERSION and ack["accepted_at"] and ack["source"] == "rclone:publink:"
    src = client.get("/web/api/admin/sources", headers=A)
    assert "AbCdEf12345" not in src.text and NC not in src.text
    row = src.json()["remotes"][0]
    assert row["share_link"] and row["accepted_ok"] and row["label"].startswith("Shared link")
    assert row["detail"] == "cloud.example.com" and src.json()["disclaimer"]["version"] == sharelink.DISCLAIMER_VERSION
    assert client.put("/web/api/admin/settings", headers=A, json={"source": "rclone:publink:"}).status_code == 200
    st = client.get("/api/v1/status", headers=A).json()
    assert st["share_link"]["ok"] and not st["share_link"]["paused"] and "public share link" in st["share_link"]["reminder"]
    assert "Shared link" in st["source_text"] and "AbCdEf12345" not in json.dumps(st)
    assert client.get("/web/api/admin/sources", headers=A).json()["share_link"]["ok"]


def test_legacy_link_after_the_new_style_fails(client, fake):
    r = add_link(client)
    assert r.status_code == 200, r.text
    assert fake.remotes()["publink"] == {"type": "webdav", "url": "https://cloud.example.com/public.php/webdav/",
                                         "vendor": "other", "user": "AbCdEf12345"}
    assert len(fake.calls("config", "create")) == 2 and fake.calls("config", "delete")


def test_password_protected_link(client, fake, caplog):
    caplog.set_level(logging.DEBUG)
    (fake.dir / "newstyle").touch()
    (fake.dir / "linkpw").write_text(LINKPW)
    r = add_link(client)
    assert r.status_code == 400 and "needs a password" in r.text and fake.remotes() == {}
    r = add_link(client, password="wrong-" + LINKPW)
    assert r.status_code == 400 and "Wrong password" in r.text and LINKPW not in r.text
    r = add_link(client, password=LINKPW)
    assert r.status_code == 200, r.text
    o = fake.remotes()["publink"]
    assert o["user"] == "anonymous" and o["pass"] == "obs:" + base64.b64encode(LINKPW.encode()).decode()
    said = everything_said(client, r)
    assert LINKPW not in said and o["pass"] not in said and "AbCdEf12345" not in said
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"][0]["has_password"] is True
    logged = " ".join(rec.getMessage() for rec in caplog.records)
    assert LINKPW not in logged and "AbCdEf12345" not in logged


def test_changing_a_link_password(client, fake):
    (fake.dir / "newstyle").touch()
    (fake.dir / "linkpw").write_text(LINKPW)
    assert add_link(client, password=LINKPW).status_code == 200
    saved = fake.remotes()["publink"]["pass"]
    pw = lambda p: client.post("/web/api/admin/sources/sharelink/password", headers=A, json={"name": "publink", "password": p})
    r = pw("")
    assert r.json() == {"ok": True, "changed": False} and fake.remotes()["publink"]["pass"] == saved
    r = pw("new-wrong-" + LINKPW)
    assert r.status_code == 400 and "Wrong password" in r.text and "kept" in r.text and LINKPW not in r.text
    assert fake.remotes()["publink"]["pass"] == saved               # put back
    (fake.dir / "linkpw").write_text("newer-" + LINKPW)
    r = pw("newer-" + LINKPW)
    assert r.json()["changed"] and fake.remotes()["publink"]["pass"].startswith("obs:")
    r = client.post("/web/api/admin/sources/sharelink/password", headers=A, json={"name": "b2", "password": "x"})
    assert r.status_code == 400


def test_source_refused_without_acceptance_and_paused_after_a_new_warning(client, service, fake, monkeypatch):
    (fake.dir / "newstyle").touch()
    assert add_link(client).status_code == 200
    service.forget_link("publink")                                  # as if never accepted
    r = client.put("/web/api/admin/settings", headers=A, json={"source": "rclone:publink:"})
    assert r.status_code == 400 and "accept" in r.text
    assert client.get("/web/api/admin/sources/browse", headers=A, params={"remote": "publink"}).status_code == 400
    assert client.post("/web/api/admin/sources/test", headers=A, json={"source": "rclone:publink:"}).status_code == 400
    acc = lambda **kw: client.post("/web/api/admin/sources/sharelink/accept", headers=A, json={
        "name": "publink", "accept": True, "disclaimer_version": sharelink.DISCLAIMER_VERSION, **kw})
    assert acc(accept=False).status_code == 400
    assert acc().status_code == 200
    assert client.put("/web/api/admin/settings", headers=A, json={"source": "rclone:publink:"}).status_code == 200
    assert not getattr(service.source, "paused", False)
    # the warning's text changes in an update: the link source pauses until it's accepted again
    monkeypatch.setattr(sharelink, "DISCLAIMER_VERSION", sharelink.DISCLAIMER_VERSION + 1)
    service.reopen_source()
    assert service.source.paused
    service.poll_once()
    assert "Paused" in service.last_poll_error and fake.calls("lsjson", "-R") == []
    assert service.work_once() == 0
    st = client.get("/api/v1/status", headers=A).json()["share_link"]
    assert st["paused"] and not st["ok"]
    row = client.get("/web/api/admin/sources", headers=A).json()["remotes"][0]
    assert row["accepted_ok"] is False
    assert acc(disclaimer_version=sharelink.DISCLAIMER_VERSION - 1).status_code == 400
    assert acc(disclaimer_version=sharelink.DISCLAIMER_VERSION).status_code == 200
    assert not getattr(service.source, "paused", False) and service.link_ack("publink")["version"] == sharelink.DISCLAIMER_VERSION


def test_removing_a_link_forgets_its_acceptance(client, service, fake):
    (fake.dir / "newstyle").touch()
    add_link(client)
    assert client.delete("/web/api/admin/sources/remotes/publink", headers=A).status_code == 200
    assert service.link_ack("publink") is None


@pytest.mark.parametrize("url", [u for u, _ in UNSUPPORTED] + ["https://drive.google.com/drive/folders/SECRET"])
def test_other_links_are_refused_by_the_server_without_touching_anything(client, fake, url):
    """Refused server-side, not just hidden in the web app: even with the warning checked."""
    r = add_link(client, url=url)
    assert r.status_code == 400 and url not in r.text and "SECRET" not in r.text
    assert fake.calls() == [] and fake.remotes() == {}


def test_plain_http_link_needs_the_tick(client, fake):
    (fake.dir / "newstyle").touch()
    r = add_link(client, url="http://203.0.113.9/s/AbCdEf12345")
    assert r.status_code == 400 and "unencrypted" in r.text
    assert add_link(client, url="http://203.0.113.9/s/AbCdEf12345", plain_ok=True).status_code == 200


def test_only_our_link_names_are_link_names(client, fake):
    r = client.post("/web/api/admin/sources/remotes", headers=A,
                    json={"provider": "b2", "name": "publink", "fields": {"account": "1", "key": PW}})
    assert r.status_code == 400


# ---------------------------------------------------------------- share keys can't touch any of it
def test_share_keys_get_403(client, service):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "guest", "scopes": ["forecast", "activity"]}).json()
    S = {"X-API-Token": k["token"]}
    for method, path, body in [
            ("get", "/web/api/admin/sources", None), ("delete", "/web/api/admin/sources/remotes/publink", None),
            ("post", "/web/api/admin/sources/sharelink/check", {"url": NC}),
            ("post", "/web/api/admin/sources/sharelink", {"url": NC, "accept": True, "disclaimer_version": 1}),
            ("post", "/web/api/admin/sources/sharelink/accept", {"name": "publink", "accept": True}),
            ("post", "/web/api/admin/sources/sharelink/password", {"name": "publink", "password": "x"})]:
        r = getattr(client, method)(path, headers=S, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (path, r.status_code)


def test_web_app_has_the_service_first_screens(client):
    js = client.get("/static/app.js").text
    for s in ("Choose your storage", "Paste a share link", "linkreminder", "disclaimer_version",
              "Link password (if the link has one)", "saved: leave blank to keep", "Why only these?",
              "Remove its saved sign-in", "Reconnect read-only", "source_problem"):
        assert s in js, s
    for gone in ("Expert: paste", "data-svc", "remotes/raw", "config/start", "sources/form", "srcfind", "dropbox"):
        assert gone not in js, gone
    # the share-link reminder is part of the card and the banners, with no way to dismiss it
    assert "ST.share_link.reminder" in js and "linkBanner(SRC.share_link)" in js


# ---------------------------------------------------------------- plain words: limited logins
def test_hand_made_forms_each_suggest_their_own_limited_login():
    from chforecast import providers
    specs = providers.specs_out()
    for k, s in specs.items():
        if any(x["secret"] for x in s["fields"]):
            assert s["tip"].startswith("Tip: use ") and s["tip"].endswith("you cancel just that one."), k
            assert "\n" not in s["tip"] and len(s["tip"]) < 200, k
    assert "Create new app password" in specs["nextcloud"]["tip"] and "app password" in specs["owncloud"]["tip"]
    assert [f["label"] for f in specs["nextcloud"]["fields"] if f["secret"]] == ["App password"]
    assert [f["label"] for f in specs["owncloud"]["fields"] if f["secret"]] == ["App password"]
    assert "read-only key limited to the one bucket" in specs["s3"]["tip"] and "one bucket" in specs["b2"]["tip"]
    assert "read-only user limited to the photo folder, with a key login" in specs["sftp"]["tip"]
    assert "read-only user" in specs["smb"]["tip"]


def test_the_how_and_why_links_point_at_real_sections():
    js = (Path(connect.__file__).parent / "webapp" / "app.js").read_text()
    assert "docs/sources.md#use-a-limited-login-recommended" in js and ">How?</a>" in js
    assert "docs/sources.md#why-only-these" in js
    doc = (Path(__file__).parents[1] / "docs" / "sources.md").read_text()
    assert "\n### Use a limited login (recommended)\n" in doc and "\n## Why only these?\n" in doc
    assert "not strong encryption" in doc and "encrypted with your password by\ndefault" in doc
    import re
    from chforecast import providers
    anchors = {re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-")
               for h in re.findall(r"^#+ (.+)$", doc, re.M)}
    for k, spec in providers.PROVIDERS.items():               # each form's "photo sources guide" section exists
        assert spec.docs in anchors, (k, spec.docs)


# ---------------------------------------------------------------- change a saved share link
NC2 = "https://cloud.example.com/s/ZyXwVu98765"


def change_link(client, **kw):
    body = {"name": "publink", "url": "", "password": "", "accept": True,
            "disclaimer_version": sharelink.DISCLAIMER_VERSION, **kw}
    return client.post("/web/api/admin/sources/sharelink/change", headers=A, json=body)


def test_change_a_link_keeps_its_name_and_the_photo_source(client, service, fake, monkeypatch):
    (fake.dir / "newstyle").touch()
    assert add_link(client).status_code == 200
    assert client.put("/web/api/admin/settings", headers=A, json={"source": "rclone:publink:"}).status_code == 200
    reopened = []
    monkeypatch.setattr(service, "reopen_source", lambda: reopened.append(1))
    r = change_link(client, url=NC2, accept=False)
    assert r.status_code == 400 and "accept" in r.text                         # a new link: the warning again
    r = change_link(client, url=NC2)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "publink" and r.json()["link_changed"] and "ZyXwVu98765" not in r.text
    assert set(fake.remotes()) == {"publink"}                                  # the tested copy is gone
    assert fake.remotes()["publink"]["url"] == "https://cloud.example.com/public.php/dav/files/ZyXwVu98765/"
    assert service.settings.source == "rclone:publink:" and reopened == [1]
    assert service.link_ack("publink")["accepted_at"]
    row = client.get("/web/api/admin/sources", headers=A).json()["remotes"][0]
    assert row["edit"] == "link" and "ZyXwVu98765" not in json.dumps(row)


def test_a_new_link_that_fails_keeps_the_saved_one(client, fake):
    (fake.dir / "newstyle").touch()
    assert add_link(client).status_code == 200
    saved = dict(fake.remotes()["publink"])
    (fake.dir / "linkpw").write_text(LINKPW)                                   # the new link needs a password
    r = change_link(client, url=NC2, password="wrong-" + LINKPW)
    assert r.status_code == 400 and "Wrong password" in r.text and LINKPW not in r.text
    assert fake.remotes() == {"publink": saved}


def test_link_change_without_a_link_changes_only_the_password(client, fake):
    (fake.dir / "newstyle").touch()
    (fake.dir / "linkpw").write_text(LINKPW)
    assert add_link(client, password=LINKPW).status_code == 200
    (fake.dir / "linkpw").write_text("newer-" + LINKPW)
    r = change_link(client, password="newer-" + LINKPW, accept=False)          # same link: no new warning
    assert r.status_code == 200 and r.json()["changed"] and not r.json()["link_changed"]
    assert base64.b64decode(fake.remotes()["publink"]["pass"][4:]).decode() == "newer-" + LINKPW
    assert change_link(client, name="b2", password="x").status_code == 400


def test_link_change_is_owner_only(client):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "guest", "scopes": ["forecast", "activity"]}).json()
    r = client.post("/web/api/admin/sources/sharelink/change", headers={"X-API-Token": k["token"]},
                    json={"name": "publink", "url": NC2})
    assert r.status_code == 403
