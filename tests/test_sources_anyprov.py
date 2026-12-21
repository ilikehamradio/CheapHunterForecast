"""Any other storage service (forms built from the storage engine's own description, its question-and-answer
setup, browser sign-in for any service that uses one) and "Paste a share link". A fake rclone plays the engine:
it records its command lines, plays each service's questions, and serves its local sign-in page on 127.0.0.1
only. No provider, sign-in page or account is ever contacted (conftest.no_internet also blocks it)."""
import base64
import configparser
import json
import logging
import sys
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import catalog, connect, sharelink
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
INFO = json.loads((Path(__file__).parent / "fixtures" / "rclone_providers.json").read_text())
PW = "Pw-never-shown-71"
CODE = "424242"
TOKEN = "login-token-never-shown-99"
LINKPW = "link-Pw-never-shown-55"
NC = "https://cloud.example.com/s/AbCdEf12345"

FAKE = r'''#!{python}
import base64, configparser, http.server, json, os, sys, threading
from pathlib import Path
d = Path({d!r}); state = d / "remotes.json"; flows = d / "flows.json"
args = sys.argv[1:]
with (d / "calls.jsonl").open("a") as f:
    f.write(json.dumps(args) + "\n")
rem = json.loads(state.read_text()) if state.exists() else {{}}
PASSWORDS = {{"pass", "password", "mailbox_password"}}

def save():
    state.write_text(json.dumps(rem))
    cp = configparser.ConfigParser(interpolation=None)
    for n, o in rem.items():
        cp[n] = o
    with open(os.environ["RCLONE_CONFIG"], "w") as f:
        cp.write(f)

def out(st="", opt=None, err=""):
    print(json.dumps({{"State": st, "Option": opt, "Error": err, "Result": ""}}))

def obscure(o):
    return {{k: ("obs:" + base64.b64encode(v.encode()).decode() if k in PASSWORDS and v and not v.startswith("obs:")
            else v) for k, v in o.items()}}

ISLOCAL = {{"Name": "config_is_local", "Help": "Use web browser to automatically authenticate rclone with remote?",
           "Default": True, "Examples": [{{"Value": "true", "Help": "Yes"}}, {{"Value": "false", "Help": "No"}}],
           "Exclusive": True, "Type": "bool"}}

def first(name, typ):
    if typ == "jottacloud":
        out("auth_type_done", {{"Name": "config_type", "Help": "Type of authentication.", "Exclusive": True,
            "Examples": [{{"Value": "standard", "Help": "Standard authentication.\nUse a personal login token."}},
                         {{"Value": "legacy", "Help": "Legacy authentication."}}], "Type": "string"}})
    elif typ == "mega":
        out("2fa", {{"Name": "config_2fa", "Help": "Two-factor authentication: please enter your 2FA code",
            "Required": True, "Type": "string"}})
    elif typ == "filen":
        out("mailbox", {{"Name": "config_second_password", "Help": "Second password of your account.",
            "IsPassword": True, "Type": "string"}})
    elif typ in ("pcloud", "zoho"):
        out("*oauth-islocal,,,", ISLOCAL)
    else:
        out()

def oauth(name, typ):
    """Like rclone: a local page on 127.0.0.1:53682 that redirects to the provider and takes the code back."""
    done = threading.Event()
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_GET(self):
            if self.path.startswith("/auth"):
                self.send_response(307)
                self.send_header("Location", "https://signin.example.invalid/authorize?client_id=x&state=fakestate")
                self.end_headers()
                return
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
            if "code=" in self.path and "state=fakestate" in self.path:
                rem[name]["token"] = json.dumps({{"access_token": "tok-never-shown"}}); save()
                done.set()
    srv = http.server.HTTPServer(("127.0.0.1", 53682), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sys.stderr.write("NOTICE: please go to the following link: http://127.0.0.1:53682/auth?state=fakestate\n")
    sys.stderr.flush()
    done.wait(60)
    srv.shutdown()
    if typ == "zoho":                     # zoho asks which team after signing in
        out("team", {{"Name": "config_team_id", "Help": "Select a team.", "Exclusive": True, "Type": "string",
                     "Examples": [{{"Value": "t1", "Help": "Hunting club"}}, {{"Value": "t2", "Help": "Family"}}]}})
    else:
        out()

if args[:2] == ["config", "dump"]:
    print(json.dumps(rem))
elif args[:2] == ["config", "delete"]:
    rem.pop(args[2], None); save()
elif args[:2] == ["config", "providers"]:
    print((d / "providers.json").read_text())
elif args[:2] == ["config", "create"]:
    rest = [a for a in args[4:] if not a.startswith("--")]
    opts = dict(zip(rest[::2], rest[1::2]))
    if "--obscure" in args:
        opts = obscure(opts)
    rem[args[2]] = {{"type": args[3], **opts}}; save()
    first(args[2], args[3])
elif args[:2] == ["config", "update"] and "--continue" in args:
    name = args[2]; st = args[args.index("--state") + 1]; res = args[args.index("--result") + 1]
    typ = rem[name]["type"]
    if st.startswith("*oauth-islocal"):
        oauth(name, typ)
    elif st == "auth_type_done":
        out("standard_token", {{"Name": "config_login_token", "Help": "Personal login token.\nGenerate it from the account security settings in the web interface of your service.", "Sensitive": True, "Type": "string"}})
    elif st == "standard_token":
        if res != {token!r}:
            out("", None, "couldn't get token: bad login token " + res)
        else:
            rem[name]["token"] = "tok-never-shown"; save(); out()
    elif st == "2fa":
        if res != {code!r}:
            sys.stderr.write("CRITICAL: config failed: 2fa code " + res + " rejected\n"); sys.exit(1)
        rem[name]["trust_token"] = "trust-never-shown"; save(); out()
    elif st == "mailbox":
        rem[name]["mailbox_password"] = "obs:" + base64.b64encode(res.encode()).decode(); save(); out()
    elif st == "team":
        rem[name]["root_folder_id"] = res; save(); out()
    else:
        out("", None, "unknown state")
elif args[:2] == ["config", "update"]:
    name = args[2]
    rest = [a for a in args[3:] if not a.startswith("--")]
    opts = dict(zip(rest[::2], rest[1::2]))
    if "--obscure" in args:
        opts = obscure(opts)
    rem[name].update(opts); save(); out()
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
    if (d / "down").exists():
        sys.stderr.write("CRITICAL: Failed: 401 Unauthorized token = %s\n" % o.get("token", "")); sys.exit(1)
    print(json.dumps([{{"Name": "feeder", "IsDir": True}}, {{"Name": "creek", "IsDir": True}},
                      {{"Name": "a.jpg", "IsDir": False}}]))
else:
    sys.stderr.write("fake rclone: unexpected " + " ".join(args) + "\n"); sys.exit(2)
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    d = tmp_path / "fake-rclone"
    d.mkdir()
    (d / "providers.json").write_text(json.dumps(INFO))
    exe = d / "rclone"
    exe.write_text(FAKE.format(python=sys.executable, d=str(d), token=TOKEN, code=CODE))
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
    yield Fake()
    import subprocess
    subprocess.run(["pkill", "-f", str(exe)], check=False)


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def everything_said(client, *responses) -> str:
    return " ".join(r.text for r in responses) + client.get("/web/api/admin/sources", headers=A).text


# ---------------------------------------------------------------- the list and the forms, from a recorded description
def test_list_leaves_out_unsafe_and_dedicated_services():
    types = {e["type"] for e in catalog.entries(INFO)}
    for bad in ("local", "alias", "crypt", "union", "http", "memory", "iclouddrive", "protondrive"):
        assert bad not in types                                   # own disk, wrappers, memory, web indexes
    for own in ("webdav", "sftp", "seafile", "dropbox"):
        assert own not in types                                   # have their own forms
    for good in ("pcloud", "box", "mega", "koofr", "jottacloud", "zoho", "yandex", "filen", "hdfs"):
        assert good in types
    e = {x["type"]: x for x in catalog.entries(INFO)}
    assert e["pcloud"]["label"] == "pCloud" and e["pcloud"]["group"] == "Cloud sign-in" and e["pcloud"]["oauth"]
    assert not e["mega"]["oauth"] and e["mega"]["group"] == "Cloud sign-in"
    assert e["dropbox" if "dropbox" in e else "zoho"]["group"] == "Cloud sign-in"
    assert e["google cloud storage"]["group"] == "Object storage" and e["hdfs"]["group"] == "Your own server or NAS"
    assert e["pcloud"]["docs"] == "https://rclone.org/pcloud/"
    assert {x["type"] for x in catalog.entries(INFO) if x["oauth"]} >= {"pcloud", "box", "jottacloud", "zoho", "yandex"}


def test_no_form_text_names_the_engine_or_its_flags():
    for e in catalog.entries(INFO):
        f = catalog.form(INFO, e["type"])
        texts = [f["label"], f["blurb"], f["note"], f["warn"], f["tip"], f["steps_title"], *f["steps"]] + [
            x for fl in f["fields"] for x in (fl["label"], fl["help"], *[c[1] for c in fl["choices"]])]
        for t in texts:
            assert "rclone" not in t.lower(), (e["type"], t)
            assert " --" not in t and not t.startswith("--"), (e["type"], t)
            assert "oauth" not in t.lower(), (e["type"], t)


def test_password_service_form_required_first_and_secrets_masked():
    f = catalog.form(INFO, "mega")
    names = [x["name"] for x in f["fields"]]
    assert names[:2] == ["user", "pass"]
    by = {x["name"]: x for x in f["fields"]}
    assert by["user"]["required"] and by["user"]["kind"] == "text" and not by["user"]["secret"]
    assert by["pass"]["kind"] == "password" and by["pass"]["secret"] and by["pass"]["obscured"] and by["pass"]["required"]
    assert by["2fa"]["label"] == "Two-step sign-in code" and by["2fa"]["secret"]
    assert all(x["advanced"] for x in f["fields"] if x["name"] not in ("user", "pass", "2fa"))
    assert "session_id" not in names and "master_key" not in names and "encoding" not in names
    for typ in ("iclouddrive", "protondrive"):                    # no official way in for other apps
        with pytest.raises(catalog.CatalogError):
            catalog.form(INFO, typ)


def test_sign_in_service_form_is_short_with_own_app_folded():
    f = catalog.form(INFO, "pcloud")
    names = [x["name"] for x in f["fields"]]
    assert "token" not in names and "auth_url" not in names and "token_url" not in names
    assert "client_credentials" not in names
    assert all(x["advanced"] for x in f["fields"])                  # nothing to type: the sign-in is the form
    cid = next(x for x in f["fields"] if x["name"] == "client_id")
    assert cid["label"].startswith("Your own app") and not cid["secret"]
    host = next(x for x in f["fields"] if x["name"] == "hostname")
    assert host["kind"] == "select" and host["preset"] == "api.pcloud.com" and len(host["choices"]) == 2
    z = {x["name"]: x for x in catalog.form(INFO, "zoho")["fields"]}
    assert not z["region"]["advanced"] and z["region"]["kind"] == "select" and z["region"]["preset"] == "com"
    box = [x["name"] for x in catalog.form(INFO, "box")["fields"]]
    assert "box_config_file" not in box                             # reads a file on this server


def test_examples_become_dropdowns_and_sub_providers_switch_fields():
    f = catalog.form(INFO, "koofr")
    assert f["fields"][0]["name"] == "provider" and f["fields"][0]["kind"] == "select"
    assert [c[0] for c in f["fields"][0]["choices"]] == ["koofr", "digistorage", "other"]
    pw = [x for x in f["fields"] if x["name"] == "password"]
    assert {x["provider"] for x in pw} == {"koofr", "digistorage", "other"}
    assert "app.koofr.net" in next(x for x in pw if x["provider"] == "koofr")["help"]
    assert next(x for x in f["fields"] if x["name"] == "endpoint")["provider"] == "other"
    assert catalog.applies("other", "other") and not catalog.applies("other", "koofr")
    assert catalog.applies("!koofr,digistorage", "other") and not catalog.applies("!koofr,digistorage", "koofr")


def test_local_files_commands_and_own_identity_are_never_offered():
    for t in ("google cloud storage", "azureblob", "box"):
        names = {x["name"] for x in catalog.form(INFO, t)["fields"]}
        assert not {n for n in names if n.endswith(("_file", "_path")) or n == "env_auth" or "command" in n}, names


def test_check_values():
    opts, secrets = catalog.check_values(INFO, "mega", {"user": " hunter@example.com ", "pass": PW, "2fa": "",
                                                       "use_https": False})
    assert opts == {"user": "hunter@example.com", "pass": PW} and secrets == [PW]
    for bad, msg in [({"user": "u"}, "Password is needed"), ({"pass": PW}, "User name is needed"),
                     ({"user": "u", "pass": PW, "token": "x"}, "no setting called"),
                     ({"user": "u", "pass": PW, "session_id": "x"}, "no setting called"),
                     ({"user": "u", "pass": "a\nb"}, "line breaks"), ({"user": ["x"], "pass": PW}, "expected text")]:
        with pytest.raises(catalog.CatalogError) as e:
            catalog.check_values(INFO, "mega", bad)
        assert msg in str(e.value) and PW not in str(e.value)
    with pytest.raises(catalog.CatalogError):
        catalog.check_values(INFO, "local", {})
    with pytest.raises(catalog.CatalogError) as e:
        catalog.check_values(INFO, "google cloud storage", {"service_account_file": "/data/rclone/rclone.conf"})
    assert "no setting called" in str(e.value)
    opts, _ = catalog.check_values(INFO, "koofr", {"provider": "other", "endpoint": "https://k.example.com",
                                                  "user": "u", "password": PW})
    assert opts["endpoint"] == "https://k.example.com"
    with pytest.raises(catalog.CatalogError) as e:
        catalog.check_values(INFO, "koofr", {"provider": "other", "user": "u", "password": PW})
    assert "Server address is needed" in str(e.value)


def test_plain_words():
    p = catalog.plain
    assert p("Your password for rclone generate one at https://app.example.com/pw.") == \
        "Your app password for this server: generate one at https://app.example.com/pw."
    assert "rclone" not in p("Leave blank normally.\n\nUse `--foo-bar` to set it. Then rclone uses it.")
    assert p("Leave blank normally.") == ""
    assert "--" not in p("The 2FA code\n\nThe value can also be provided with --protondrive-2fa=000000")
    assert len(p("word " * 200)) <= 222


# ---------------------------------------------------------------- the question-and-answer setup, step by step
def start(client, typ, fields=None):
    return client.post("/web/api/admin/sources/config/start", headers=A, json={"type": typ, "fields": fields or {}})


def answer(client, value):
    return client.post("/web/api/admin/sources/config/answer", headers=A, json={"value": value})


def test_password_service_with_a_two_step_code(client, fake):
    r = start(client, "mega", {"user": "hunter@example.com", "pass": PW})
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["step"] == "question" and q["question"]["label"].startswith("Two-factor authentication")
    assert q["question"]["required"]
    assert fake.calls("config", "create")[0][:4] == ["config", "create", "mega", "mega"]
    assert "--non-interactive" in fake.calls("config", "create")[0] and "--obscure" in fake.calls("config", "create")[0]
    cur = client.get("/web/api/admin/sources", headers=A).json()
    assert cur["config"]["step"] == "question" and cur["pending"]["kind"] == "config"
    r2 = answer(client, CODE)
    assert r2.status_code == 200 and r2.json()["step"] == "done" and r2.json()["listing"]["dirs"] == ["creek", "feeder"]
    cont = fake.calls("config", "update")[-1]
    assert cont[3:] == ["--continue", "--state", "2fa", "--result", CODE, "--non-interactive"]
    rem = client.get("/web/api/admin/sources", headers=A).json()["remotes"]
    assert rem[0]["label"] == "MEGA" and rem[0]["detail"] == "hunter@example.com" and rem[0]["secret_set"]
    assert PW not in everything_said(client, r, r2) and "trust-never-shown" not in everything_said(client)


def test_wrong_code_ends_the_setup_and_keeps_nothing(client, fake, caplog):
    caplog.set_level(logging.DEBUG)
    start(client, "mega", {"user": "hunter@example.com", "pass": PW})
    r = answer(client, "999999")
    assert r.status_code == 400 and "code" in r.json()["detail"] and "rclone" not in r.text
    assert "999999" not in r.text and fake.remotes() == {}
    assert client.get("/web/api/admin/sources", headers=A).json()["config"] is None
    assert not any("999999" in rec.getMessage() or PW in rec.getMessage() for rec in caplog.records)
    assert answer(client, CODE).status_code == 400                  # nothing is waiting any more


def test_choice_then_secret_token(client, fake, caplog):
    caplog.set_level(logging.DEBUG)
    r = start(client, "jottacloud")
    q = r.json()["question"]
    assert q["kind"] == "select" and q["exclusive"] and [c[0] for c in q["choices"]] == ["standard", "legacy"]
    assert answer(client, "nonsense").status_code == 400            # only the choices offered
    r = answer(client, "standard")
    q = r.json()["question"]
    assert q["label"] == "Personal login token" and q["secret"] and q["kind"] == "password"
    r = answer(client, "wrong-" + TOKEN)
    assert r.status_code == 400 and TOKEN not in r.text and fake.remotes() == {}
    assert not any(TOKEN in rec.getMessage() for rec in caplog.records)
    start(client, "jottacloud")
    answer(client, "standard")
    r = answer(client, TOKEN)
    assert r.json()["step"] == "done" and TOKEN not in r.text
    assert "tok-never-shown" not in everything_said(client, r)


def test_a_second_password_question_is_masked(client, fake):
    r = start(client, "filen", {"email": "hunter@example.com", "password": PW, "api_key": "k-" + PW})
    q = r.json()["question"]
    assert q["secret"] and q["kind"] == "password"
    r2 = answer(client, "mailbox-" + PW)
    assert r2.json()["step"] == "done"
    assert fake.remotes()["filen"]["mailbox_password"].startswith("obs:")
    assert PW not in everything_said(client, r, r2)


def test_browser_sign_in_for_any_sign_in_service(client, fake):
    r = start(client, "pcloud")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["step"] == "oauth" and s["auth_url"].startswith("https://signin.example.invalid/")
    upd = fake.calls("config", "update")[-1]
    assert upd[3:] == ["--continue", "--state", "*oauth-islocal,,,", "--result", "true", "--non-interactive"]
    bad = client.post("/web/api/admin/sources/oauth/finish", headers=A,
                      json={"url": "http://localhost:53682/?code=abc&state=other"})
    assert bad.status_code == 400 and "doesn't belong" in bad.text
    assert client.get("/web/api/admin/sources/config", headers=A).json()["config"]["step"] == "oauth"
    r = client.post("/web/api/admin/sources/oauth/finish", headers=A,
                    json={"url": "http://localhost:53682/?code=abc&state=fakestate"})
    assert r.status_code == 200, r.text
    assert r.json()["step"] == "done"
    rem = client.get("/web/api/admin/sources", headers=A).json()["remotes"]
    assert rem == [{"name": "pcloud", "type": "pcloud", "connected": True, "label": "pCloud", "detail": "",
                    "secret_set": True}]


def test_sign_in_then_a_question(client, fake):
    s = start(client, "zoho", {"region": "com"}).json()
    assert s["step"] == "oauth"
    r = client.post("/web/api/admin/sources/oauth/finish", headers=A,
                    json={"url": "http://127.0.0.1:53682/?code=abc&state=fakestate"}).json()
    assert r["step"] == "question" and r["question"]["choices"] == [["t1", "Hunting club"], ["t2", "Family"]]
    assert answer(client, "t1").json()["step"] == "done"
    assert fake.remotes()["zoho"]["root_folder_id"] == "t1"


def test_cancel_removes_the_half_made_connection(client, fake):
    start(client, "pcloud")
    assert "pcloud" in fake.remotes()
    assert client.post("/web/api/admin/sources/config/cancel", headers=A).status_code == 200
    assert fake.remotes() == {}
    out = client.get("/web/api/admin/sources", headers=A).json()
    assert out["config"] is None and out["pending"] is None


def test_expired_setup_is_dropped(client, fake, monkeypatch):
    start(client, "mega", {"user": "h@example.com", "pass": PW})
    monkeypatch.setattr(connect, "FLOW_TTL", -1)
    assert client.get("/web/api/admin/sources", headers=A).json()["config"] is None
    r = answer(client, CODE)
    assert r.status_code == 400 and "start again" in r.text and fake.remotes() == {}


def test_generated_form_rejects_what_it_never_offered(client, fake):
    for typ, fields in [("local", {}), ("alias", {"remote": "x:"}), ("crypt", {}), ("webdav", {"url": "https://x"}),
                        ("google cloud storage", {"service_account_file": "/etc/passwd"}),
                        ("mega", {"user": "u", "pass": PW, "ssh": "id"}),
                        ("iclouddrive", {"apple_id": "a@example.com", "password": PW}),
                        ("protondrive", {"username": "u", "password": PW})]:
        r = start(client, typ, fields)
        assert r.status_code == 400 and PW not in r.text, (typ, r.text)
    assert fake.calls("config", "create") == []


def test_names_are_made_up_and_numbered(client, fake):
    start(client, "mega", {"user": "a@example.com", "pass": PW})
    answer(client, CODE)
    start(client, "mega", {"user": "b@example.com", "pass": PW})
    answer(client, CODE)
    assert sorted(fake.remotes()) == ["mega", "mega2"]
    r = client.post("/web/api/admin/sources/remotes", headers=A,
                    json={"provider": "b2", "fields": {"account": "1", "key": PW}})
    assert r.status_code == 200 and r.json()["name"] == "b2"


# ---------------------------------------------------------------- share links: what each link is
@pytest.mark.parametrize("url,kind", [
    (NC, "nextcloud"), ("https://example.com/nextcloud/index.php/s/AbCdEf12345", "nextcloud"),
    ("https://cloud.example.com/s/AbCdEf12345?path=%2FCams", "nextcloud"),
    ("http://192.168.1.20/s/AbCdEf12345", "nextcloud"),
    ("https://acct.blob.core.windows.net/trailcams?sv=2024-01-01&sr=c&sp=rl&sig=abc%2Fdef", "azure_sas"),
    ("https://acct.blob.core.windows.net/trailcams/2026", "azure_public"),
    ("https://my-cams.s3.us-west-2.amazonaws.com/feeder/", "s3_public"),
    ("https://s3.amazonaws.com/my-cams/feeder", "s3_public"),
    ("https://storage.googleapis.com/my-cams/feeder", "gcs_public"),
    ("https://console.cloud.google.com/storage/browser/my-cams", "gcs_public"),
    ("https://pixeldrain.com/d/abcd1234", "pixeldrain"),
    ("https://archive.org/details/trailcam-2026", "internetarchive"),
])
def test_readable_links(url, kind):
    c = sharelink.classify(url)
    assert c["ok"] and c["kind"] == kind
    assert url not in json.dumps(c)                                 # the link is never echoed


@pytest.mark.parametrize("url,service,offer", [
    ("https://drive.google.com/drive/folders/1AbCdEf", "Google Drive", ("oauth", "drive")),
    ("https://www.dropbox.com/scl/fo/abc/xyz?rlkey=1", "Dropbox", ("oauth", "dropbox")),
    ("https://1drv.ms/f/s!AbCd", "OneDrive", ("oauth", "onedrive")),
    ("https://contoso.sharepoint.com/:f:/g/abc", "OneDrive", ("oauth", "onedrive")),
    ("https://mega.nz/folder/AbCd#key", "MEGA", ("service", "mega")),
        ("https://app.box.com/s/abcdef", "Box", ("service", "box")),
    ("https://u.pcloud.link/publink/show?code=XZ", "pCloud", ("service", "pcloud")),
    ("https://disk.yandex.ru/d/AbCd", "Yandex Disk", ("service", "yandex")),
    ("https://www.jottacloud.com/s/abcdef", "Jottacloud", ("service", "jottacloud")),
    ("https://seafile.example.com/d/0123456789abcdef/", "Seafile", ("form", "seafile")),
    ("https://gofile.me/7AbCd/xyz", "Synology", ("form", "smb")),
    ("https://app.filen.io/#/d/0a1b2c3d-0000-4000-8000-000000000000%23fakekey", "Filen", ("service", "filen")),
])
def test_links_that_need_sign_in(url, service, offer):
    c = sharelink.classify(url)
    assert not c["ok"] and c["kind"] == "signin" and c["service"] == service
    assert (c["offer"]["kind"], c["offer"]["key"]) == offer
    assert url not in json.dumps(c) and "rclone" not in c["message"]
    with pytest.raises(sharelink.LinkError):
        sharelink.candidates(url)


def test_unknown_and_broken_links():
    for url in ("https://photos.google.com/share/AbCd", "https://www.icloud.com/iclouddrive/0AbCd#Cams",
                "https://drive.proton.me/urls/ABCDEF#xyz"):
        c = sharelink.classify(url)
        assert not c["ok"] and c["offer"] is None and "from the list" in c["message"], url
    c = sharelink.classify("https://example.com/some/page")
    assert c["kind"] == "unknown" and "Nextcloud" in c["message"]
    assert sharelink.classify("https://wetransfer.com/downloads/abc")["kind"] == "unsupported"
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
    with pytest.raises(sharelink.LinkError):
        sharelink.candidates("https://pixeldrain.com/d/abcd1234", "pw")           # no password for these


def test_other_candidates():
    (c,) = sharelink.candidates("https://acct.blob.core.windows.net/trailcams/2026?sv=1&sig=SIGNATURE")
    assert c.type == "azureblob" and c.opts["sas_url"].endswith("sig=SIGNATURE") and c.start == "trailcams/2026"
    assert "SIGNATURE" in c.secrets
    (c,) = sharelink.candidates("https://acct.blob.core.windows.net/trailcams")
    assert c.opts == {"account": "acct"}
    (c,) = sharelink.candidates("https://my-cams.s3.us-west-2.amazonaws.com/feeder/")
    assert c.type == "s3" and c.opts["region"] == "us-west-2" and c.opts["env_auth"] == "false"
    assert "access_key_id" not in c.opts and c.start == "my-cams/feeder"
    (c,) = sharelink.candidates("https://storage.googleapis.com/my-cams/feeder")
    assert c.type == "google cloud storage" and c.opts == {"anonymous": "true"} and c.start == "my-cams/feeder"
    (c,) = sharelink.candidates("https://pixeldrain.com/d/abcd1234/cams")
    assert c.opts == {"root_folder_id": "abcd1234"} and c.start == "cams"
    (c,) = sharelink.candidates("https://archive.org/details/trailcam-2026")
    assert c.type == "internetarchive" and c.opts == {} and c.start == "trailcam-2026"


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


def test_links_that_need_sign_in_are_refused_without_touching_anything(client, fake):
    r = add_link(client, url="https://www.dropbox.com/scl/fo/abc/xyz?rlkey=SECRET")
    assert r.status_code == 400 and "Sign in to Dropbox" in r.text and "SECRET" not in r.text
    assert fake.calls("config", "create") == []


def test_plain_http_link_needs_the_tick(client, fake):
    (fake.dir / "newstyle").touch()
    r = add_link(client, url="http://203.0.113.9/s/AbCdEf12345")
    assert r.status_code == 400 and "unencrypted" in r.text
    assert add_link(client, url="http://203.0.113.9/s/AbCdEf12345", plain_ok=True).status_code == 200


def test_only_our_link_names_are_link_names(client, fake):
    r = client.post("/web/api/admin/sources/remotes", headers=A,
                    json={"provider": "b2", "name": "publink", "fields": {"account": "1", "key": PW}})
    assert r.status_code == 400
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A,
                    json={"config": "[publink3]\ntype = pcloud\n"})
    assert r.status_code == 400


# ---------------------------------------------------------------- share keys can't touch any of it
def test_share_keys_get_403(client, service):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "guest", "scopes": ["forecast", "activity"]}).json()
    S = {"X-API-Token": k["token"]}
    for method, path, body in [
            ("get", "/web/api/admin/sources", None), ("get", "/web/api/admin/sources/form?type=pcloud", None),
            ("post", "/web/api/admin/sources/config/start", {"type": "pcloud", "fields": {}}),
            ("post", "/web/api/admin/sources/config/answer", {"value": "x"}),
            ("get", "/web/api/admin/sources/config", None), ("post", "/web/api/admin/sources/config/cancel", {}),
            ("post", "/web/api/admin/sources/sharelink/check", {"url": NC}),
            ("post", "/web/api/admin/sources/sharelink", {"url": NC, "accept": True, "disclaimer_version": 1}),
            ("post", "/web/api/admin/sources/sharelink/accept", {"name": "publink", "accept": True}),
            ("post", "/web/api/admin/sources/sharelink/password", {"name": "publink", "password": "x"})]:
        r = getattr(client, method)(path, headers=S, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (path, r.status_code)


def test_web_app_has_the_service_first_screens(client):
    js = client.get("/static/app.js").text
    for s in ("Choose your storage", "Paste a share link", "data-svc", "More options", "linkreminder",
              "disclaimer_version", "Link password (if the link has one)", "saved: leave blank to keep",
              "Expert: paste"):
        assert s in js, s
    # the share-link reminder is part of the card and the banners, with no way to dismiss it
    assert "ST.share_link.reminder" in js and "linkBanner(SRC.share_link)" in js


# ---------------------------------------------------------------- plain words: Filen, and limited logins
def test_filen_link_says_why_it_needs_the_account():
    c = sharelink.classify("https://app.filen.io/#/d/0a1b2c3d-0000-4000-8000-000000000000%23fakekey")
    assert c["kind"] == "signin" and c["offer"] == {"kind": "service", "key": "filen"}
    assert "end to end" in c["message"] and "public links too" in c["message"]
    assert "Filen account" in c["message"] and "without a password" in c["message"]
    assert c["button"] == "Connect your Filen account instead"
    assert "button" not in sharelink.classify("https://www.dropbox.com/scl/fo/abc/xyz?rlkey=1")


def test_filen_form_shows_the_api_key_steps_the_full_access_and_a_safer_way():
    f = catalog.form(INFO, "filen")
    assert f["steps_title"] == "Get your API key in 3 steps" and len(f["steps"]) == 3
    assert "https://github.com/FilenCloudDienste/filen-cli" in f["steps"][0] and "Releases" in f["steps"][0]
    assert "`filen export-api-key`" in f["steps"][1] and "paste" in f["steps"][2]
    assert "full access to your whole Filen account" in f["warn"] and "no read-only option" in f["warn"]
    assert "email, password and API key" in f["warn"]
    assert "Filen CLI" in f["note"] and "SFTP" in f["note"] and "SMB" in f["note"] and "NAS" in f["note"]
    assert f["tip"] == ""                                           # no limited login to suggest: the warning says so
    key = next(x for x in f["fields"] if x["name"] == "api_key")
    assert key["kind"] == "password" and "step 3" in key["help"]


def test_password_forms_suggest_a_limited_login_and_browser_sign_ins_dont():
    mega = catalog.form(INFO, "mega")
    assert mega["tip"] == catalog.TIP and "app password or a read-only key" in mega["tip"]
    assert "lost or stolen" in mega["tip"] and mega["warn"] == "" and mega["steps"] == []
    for typ in ("pcloud", "box", "zoho"):                           # the password never reaches the server
        assert catalog.form(INFO, typ)["tip"] == ""
    tips = {e["type"]: catalog.form(INFO, e["type"])["tip"] for e in catalog.entries(INFO)}
    assert all(t in ("", catalog.TIP) for k, t in tips.items() if k != "filen")
    assert {k for k, t in tips.items() if t} >= {"mega", "koofr", "azureblob", "pixeldrain", "internetarchive"}
    assert not tips["hdfs"]                                         # nothing secret to ask


def test_hand_made_forms_each_suggest_their_own_limited_login():
    from chforecast import providers
    specs = providers.specs_out()
    for k, s in specs.items():
        if any(x["secret"] for x in s["fields"]):
            assert s["tip"].startswith("Tip: use ") and s["tip"].endswith("you cancel just that one."), k
            assert "\n" not in s["tip"] and len(s["tip"]) < 200, k
    assert "Create new app password" in specs["nextcloud"]["tip"] and "app password" in specs["owncloud"]["tip"]
    assert "read-only key limited to the one bucket" in specs["s3"]["tip"] and "one bucket" in specs["b2"]["tip"]
    assert "read-only user limited to the photo folder, with a key login" in specs["sftp"]["tip"]
    assert "read-only user" in specs["smb"]["tip"] and "read-only user" in specs["ftp"]["tip"]


def test_the_how_link_points_at_a_real_section():
    js = (Path(catalog.__file__).parent / "webapp" / "app.js").read_text()
    assert "docs/sources.md#use-a-limited-login-recommended" in js and ">How?</a>" in js
    doc = (Path(__file__).parents[1] / "docs" / "sources.md").read_text()
    assert "\n### Use a limited login (recommended)\n" in doc and "\n### Filen\n" in doc
    assert "not strong encryption" in doc and "encrypted with your password by\ndefault" in doc
