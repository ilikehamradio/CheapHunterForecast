"""Photo sources against real, throwaway servers on 127.0.0.1: `rclone serve` (WebDAV, SFTP, FTP/FTPS, S3) from a
temporary folder of made-up JPEGs. Each test connects through the web-app API, picks the camera folder, saves it as
the photo source, and processes the photos. No real account or provider is involved. SMB, S3 (SeaweedFS) and FTPS (pure-ftpd) run in
containers: tools/test_sources_docker.sh."""
import json
import os
import shutil
import socket
import subprocess
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import hostkey
from chforecast.api import create_app

from .conftest import jpeg

A = {"X-API-Token": "test-token"}
PW = "live-test-Pw-93"
pytestmark = pytest.mark.skipif(shutil.which("rclone") is None, reason="rclone not installed")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port, proc, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if proc.poll() is not None:
            raise RuntimeError("rclone serve exited: " + proc.stderr.read().decode()[-500:])
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("rclone serve didn't start")


@pytest.fixture
def photos(tmp_path):
    """root/trailcam/{feeder,creek}/*.jpg: 'trailcam' is a bucket for S3, a folder elsewhere."""
    root = tmp_path / "served"
    for cam, n in (("feeder", 2), ("creek", 1)):
        d = root / "trailcam" / cam
        d.mkdir(parents=True)
        for i in range(n):
            (d / f"IMG_{i}.JPG").write_bytes(jpeg(datetime(2026, 11, 1, 6, 10 * i + (cam == "creek")),
                                                  color=(90 + 40 * i, 120, 60)))
    return root


@pytest.fixture
def serve(tmp_path):
    procs = []

    def start(proto, root, *args):
        port = free_port()
        p = subprocess.Popen(["rclone", "serve", proto, str(root), "--addr", f"127.0.0.1:{port}", "--read-only",
                              "--config", str(tmp_path / "serve-none.conf"), *args],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        procs.append(p)
        wait_port(port, p)
        return port
    yield start
    for p in procs:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def connect_and_process(client, service, provider, fields, name, folder):
    """Test connection, browse to the camera folder, use it as the source, and process every photo."""
    r = client.post("/web/api/admin/sources/remotes", headers=A,
                    json={"provider": provider, "name": name, "fields": fields})
    assert r.status_code == 200, r.text
    assert PW not in r.text
    out = r.json()
    b = client.get("/web/api/admin/sources/browse", headers=A, params={"remote": name, "path": folder}).json()
    assert b["dirs"] == ["creek", "feeder"], b
    spec = f"rclone:{name}:{folder}"
    t = client.post("/web/api/admin/sources/test", headers=A, json={"source": spec}).json()
    assert t == {"ok": True, "photos": 3, "cameras": {"feeder": 2, "creek": 1}}, t
    assert client.put("/web/api/admin/settings", headers=A, json={"source": spec}).status_code == 200
    service.poll_once()
    assert service.last_poll_error is None
    assert service.work_once() == 3
    cams = dict(service.reader().execute("SELECT camera, COUNT(*) FROM photos WHERE status = 'done' GROUP BY camera").fetchall())
    assert cams == {"feeder": 2, "creek": 1}
    assert PW not in client.get("/web/api/admin/sources", headers=A).text
    return out


@pytest.mark.parametrize("provider", ["webdav", "nextcloud", "owncloud"])
def test_webdav_family(client, service, photos, serve, provider):
    """Nextcloud and ownCloud are WebDAV with rclone's vendor setting; rclone's server stands in for them."""
    base = "/remote.php/dav/files/hunter/"
    port = serve("webdav", photos, "--user", "hunter", "--pass", PW, "--baseurl", base)
    out = connect_and_process(client, service, provider, {
        "url": f"http://127.0.0.1:{port}{base}", "user": "hunter", "pass": PW, "plain_ok": True}, "dav", "trailcam")
    assert out["listing"]["dirs"] == ["trailcam"]


def test_webdav_wrong_password_keeps_nothing(client, photos, serve):
    port = serve("webdav", photos, "--user", "hunter", "--pass", PW)
    r = client.post("/web/api/admin/sources/remotes", headers=A, json={"provider": "webdav", "name": "dav", "fields": {
        "url": f"http://127.0.0.1:{port}/", "user": "hunter", "pass": "wrong-" + PW, "plain_ok": True}})
    assert r.status_code == 400 and "Couldn't connect" in r.text and PW not in r.text, r.text
    assert client.get("/web/api/admin/sources", headers=A).json()["remotes"] == []


@pytest.fixture
def ssh_keys(tmp_path):
    if shutil.which("ssh-keygen") is None:
        pytest.skip("ssh-keygen not installed")
    d = tmp_path / "keys"
    d.mkdir()
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(d / "host")], check=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "key-pass-77", "-f", str(d / "user")], check=True)
    return d


def fingerprint_of(pub):
    return subprocess.run(["ssh-keygen", "-lf", str(pub)], capture_output=True, text=True, check=True).stdout.split()[1]


def test_sftp_password_after_confirming_the_host_key(client, service, photos, serve, ssh_keys):
    port = serve("sftp", photos, "--user", "hunter", "--pass", PW, "--key", str(ssh_keys / "host"))
    k = client.post("/web/api/admin/sources/sftp/hostkey", headers=A, json={"host": "127.0.0.1", "port": port}).json()
    assert k["fingerprint"] == fingerprint_of(ssh_keys / "host.pub")      # the same as ssh-keygen shows
    connect_and_process(client, service, "sftp", {"host": "127.0.0.1", "port": str(port), "user": "hunter",
                                                  "pass": PW, "host_key_fingerprint": k["fingerprint"]},
                        "nas", "trailcam")


def test_sftp_private_key_with_passphrase(client, service, photos, serve, ssh_keys):
    port = serve("sftp", photos, "--key", str(ssh_keys / "host"), "--authorized-keys", str(ssh_keys / "user.pub"))
    fp = hostkey.scan("127.0.0.1", port)["fingerprint"]
    connect_and_process(client, service, "sftp", {
        "host": "127.0.0.1", "port": str(port), "user": "hunter", "key_pem": (ssh_keys / "user").read_text(),
        "key_file_pass": "key-pass-77", "host_key_fingerprint": fp}, "nas", "trailcam")
    key = service.settings.data_dir / "rclone" / "ssh" / "nas.key"
    assert oct(key.stat().st_mode & 0o777) == "0o600"


def test_sftp_refuses_a_server_whose_key_changed(client, service, photos, serve, ssh_keys, tmp_path):
    """After the first connection the key is pinned: a different server on the same address is refused."""
    port = serve("sftp", photos, "--user", "hunter", "--pass", PW, "--key", str(ssh_keys / "host"))
    fp = hostkey.scan("127.0.0.1", port)["fingerprint"]
    connect_and_process(client, service, "sftp", {"host": "127.0.0.1", "port": str(port), "user": "hunter",
                                                  "pass": PW, "host_key_fingerprint": fp}, "nas", "trailcam")
    # rewrite the pinned key as if the server had changed (an impostor or a reinstall)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / "other")], check=True)
    kh = service.settings.data_dir / "rclone" / "ssh" / "nas.known_hosts"
    kh.write_text(f"[127.0.0.1]:{port} " + " ".join((tmp_path / "other.pub").read_text().split()[:2]) + "\n")
    r = client.get("/web/api/admin/sources/browse", headers=A, params={"remote": "nas", "path": ""})
    assert r.status_code == 400 and "isn't the one you trusted" in r.json()["detail"], r.text


def test_ftp_plain_with_the_warning_ticked(client, service, photos, serve):
    port = serve("ftp", photos, "--user", "hunter", "--pass", PW)
    fields = {"host": "127.0.0.1", "port": str(port), "user": "hunter", "pass": PW, "security": "none"}
    r = client.post("/web/api/admin/sources/remotes", headers=A, json={"provider": "ftp", "name": "f", "fields": fields})
    assert r.status_code == 400 and "home network" in r.text
    connect_and_process(client, service, "ftp", {**fields, "plain_ok": True}, "ftp", "trailcam")


def test_s3_compatible_endpoint(client, service, photos, serve):
    port = serve("s3", photos, "--auth-key", f"AKLIVETEST,{PW}")
    out = connect_and_process(client, service, "s3", {
        "provider": "Other", "endpoint": f"http://127.0.0.1:{port}", "region": "us-east-1",
        "access_key_id": "AKLIVETEST", "secret_access_key": PW, "bucket": "trailcam", "plain_ok": True},
        "s3cams", "trailcam")
    assert out["start"] == "trailcam"


def test_other_pasted_section(client, service, photos, serve):
    """"Other": a pasted section, checked against the real rclone's backend and option list."""
    port = serve("webdav", photos, "--user", "hunter", "--pass", PW)
    obscured = subprocess.run(["rclone", "obscure", "--", PW], capture_output=True, text=True, check=True).stdout.strip()
    text = f"[mydav]\ntype = webdav\nurl = http://127.0.0.1:{port}/\nvendor = other\nuser = hunter\npass = {obscured}\n"
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A, json={"config": text})
    assert r.status_code == 200, r.text
    assert obscured not in r.text and r.json()["listing"]["dirs"] == ["trailcam"]
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A,
                    json={"name": "x", "config": "type = webdav\nurl = http://x/\nbogus_option = 1"})
    assert r.status_code == 400 and "no option called" in r.text
    r = client.post("/web/api/admin/sources/remotes/raw", headers=A,
                    json={"name": "y", "config": "type = webdav\nurl = http://x/\nbearer_token_command = id"})
    assert r.status_code == 400 and "runs a program" in r.text


def test_passwords_are_obscured_in_rclone_conf(client, service, photos, serve):
    port = serve("webdav", photos, "--user", "hunter", "--pass", PW, "--baseurl", "/remote.php/dav/files/hunter/")
    r = client.post("/web/api/admin/sources/remotes", headers=A, json={"provider": "nextcloud", "name": "nc", "fields": {
        "url": f"http://127.0.0.1:{port}/remote.php/dav/files/hunter/", "user": "hunter", "pass": PW, "plain_ok": True}})
    assert r.status_code == 200, r.text
    conf = service.settings.data_dir / "rclone" / "rclone.conf"
    text = conf.read_text()
    assert PW not in text and "pass = " in text
    stored = [ln.split("=", 1)[1].strip() for ln in text.splitlines() if ln.startswith("pass")][0]
    revealed = subprocess.run(["rclone", "reveal", "--", stored], capture_output=True, text=True, check=True,
                              env={**os.environ, "RCLONE_CONFIG": str(conf)}).stdout.strip()
    assert revealed == PW                            # obscured, not encrypted: rclone can read it back


def test_values_starting_with_a_dash_are_values_not_flags(client, service, photos, serve):
    """rclone reads an argument starting with "-" as a flag. A password may start with one, and so may an obscured
    password (random base64url: 1 in 64), as when a share link's old password is put back."""
    from chforecast import connect
    dash = "-" + PW
    port = serve("webdav", photos, "--user", "hunter", "--pass", dash)
    r = client.post("/web/api/admin/sources/remotes", headers=A, json={"provider": "webdav", "name": "dav", "fields": {
        "url": f"http://127.0.0.1:{port}/", "user": "hunter", "pass": dash, "plain_ok": True}})
    assert r.status_code == 200 and r.json()["listing"]["dirs"] == ["trailcam"], r.text
    rc = connect.Rclone(service.settings.data_dir)
    obscured = next(o for o in iter(lambda: rc.run("obscure", "--", dash).strip(), None) if o.startswith("-"))
    rc.run("config", "update", "dav", "--non-interactive", "--no-obscure", *connect.option_args({"pass": obscured}))
    assert json.loads(rc.run("config", "dump"))["dav"]["pass"] == obscured
    assert rc.run("reveal", "--", obscured).strip() == dash
    with pytest.raises(connect.ConnectError, match="start with -"):
        connect.check_name("--no-obscure")


# ---------------------------------------------------------------- "Paste a share link": a Nextcloud-style public share
@pytest.mark.parametrize("style", ["current", "legacy", "password"])
def test_share_link_end_to_end(client, service, photos, serve, style):
    """A local WebDAV server answering like Nextcloud's public-share endpoints: /public.php/dav/files/TOKEN
    (Nextcloud 29+, user `anonymous` + the share password if set) or the older /public.php/webdav (the token as user,
    the share password as password). The pasted link is http://127.0.0.1:PORT/s/TOKEN?path=/trailcam."""
    from chforecast import sharelink
    token = "AbCdEf12345"
    if style == "current":
        port = serve("webdav", photos, "--baseurl", f"/public.php/dav/files/{token}")
    elif style == "legacy":
        port = serve("webdav", photos, "--baseurl", "/public.php/webdav", "--user", token, "--pass", PW)
    else:
        port = serve("webdav", photos, "--baseurl", f"/public.php/dav/files/{token}", "--user", "anonymous",
                     "--pass", PW)
    url = f"http://127.0.0.1:{port}/s/{token}?path=%2Ftrailcam"

    def add(password):
        return client.post("/web/api/admin/sources/sharelink", headers=A, json={
            "url": url, "password": password, "accept": True, "plain_ok": True,
            "disclaimer_version": sharelink.DISCLAIMER_VERSION})
    if style == "password":
        r = add("")
        assert r.status_code == 400 and "needs a password" in r.text, r.text
        r = add("wrong-" + PW)
        assert r.status_code == 400 and "Wrong password" in r.text, r.text
    r = add("" if style == "current" else PW)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["start"] == "trailcam" and out["listing"]["dirs"] == ["creek", "feeder"]
    assert token not in r.text and PW not in r.text
    spec = f"rclone:{out['name']}:trailcam"
    t = client.post("/web/api/admin/sources/test", headers=A, json={"source": spec}).json()
    assert t == {"ok": True, "photos": 3, "cameras": {"feeder": 2, "creek": 1}}, t
    assert client.put("/web/api/admin/settings", headers=A, json={"source": spec}).status_code == 200
    service.poll_once()
    assert service.last_poll_error is None
    assert service.work_once() == 3
    st = client.get("/api/v1/status", headers=A)
    assert st.json()["share_link"]["ok"] and token not in st.text and PW not in st.text
    assert token not in client.get("/web/api/admin/sources", headers=A).text
    conf = (service.settings.data_dir / "rclone" / "rclone.conf").read_text()
    assert PW not in conf                                            # the share password is obscured


# ---------------------------------------------------------------- containers (tools/test_sources_docker.sh)
SMB = os.environ.get("CHF_TEST_SMB")          # host:port:share:user:pass
S3 = os.environ.get("CHF_TEST_S3")            # endpoint|access|secret|bucket (SeaweedFS)
FTPS = os.environ.get("CHF_TEST_FTPS")        # host:port:user:pass (explicit TLS, self-signed)


@pytest.mark.skipif(not SMB, reason="CHF_TEST_SMB not set (tools/test_sources_docker.sh)")
def test_smb_share_from_a_container(client, service):
    host, port, share, user, pw = SMB.split(":", 4)
    connect_and_process(client, service, "smb", {"host": host, "port": port, "share": share, "user": user,
                                                 "pass": pw}, "nas", f"{share}/trailcam")


@pytest.mark.skipif(not S3, reason="CHF_TEST_S3 not set (tools/test_sources_docker.sh)")
def test_s3_server_from_a_container(client, service):
    endpoint, ak, sk, bucket = S3.split("|")
    connect_and_process(client, service, "s3", {"provider": "Other", "endpoint": endpoint, "access_key_id": ak,
                                                "secret_access_key": sk, "bucket": bucket, "plain_ok": True},
                        "s3server", f"{bucket}/trailcam")


@pytest.mark.skipif(not FTPS, reason="CHF_TEST_FTPS not set (tools/test_sources_docker.sh)")
def test_ftps_from_a_container(client, service):
    host, port, user, pw = FTPS.split(":", 3)
    fields = {"host": host, "port": port, "user": user, "pass": pw}         # explicit FTPS is the default
    r = client.post("/web/api/admin/sources/remotes", headers=A, json={"provider": "ftp", "name": "f", "fields": fields})
    assert r.status_code == 400 and "isn't trusted" in r.text and pw not in r.text, r.text   # self-signed: refused
    connect_and_process(client, service, "ftp", {"host": host, "port": port, "user": user, "pass": pw,
                                                 "no_check_certificate": True}, "ftps", "trailcam")


# ---------------------------------------------------------------- the real engine's questions, offline
def test_real_engine_questions_and_sign_in_start(client):
    """The real rclone's question-and-answer setup through the API, up to the point where it would contact the
    service: Jottacloud's first two questions, and pCloud's browser sign-in link (only rclone's own local page is
    read; the provider's page is never opened). Each is cancelled, and nothing is kept."""
    r = client.post("/web/api/admin/sources/config/start", headers=A, json={"type": "jottacloud", "fields": {}})
    assert r.status_code == 200, r.text
    q = r.json()["question"]
    assert q["kind"] == "select" and "standard" in [c[0] for c in q["choices"]] and "rclone" not in r.text.lower()
    r = client.post("/web/api/admin/sources/config/answer", headers=A, json={"value": "standard"})
    assert r.json()["question"]["secret"] and r.json()["question"]["kind"] == "password"
    client.post("/web/api/admin/sources/config/cancel", headers=A)
    r = client.post("/web/api/admin/sources/config/start", headers=A, json={"type": "pcloud", "fields": {}})
    assert r.status_code == 200, r.text
    assert r.json()["step"] == "oauth" and r.json()["auth_url"].startswith("https://my.pcloud.com/oauth2/authorize")
    client.post("/web/api/admin/sources/config/cancel", headers=A)
    out = client.get("/web/api/admin/sources", headers=A).json()
    assert out["remotes"] == [] and out["config"] is None and out["pending"] is None
    assert {e["type"] for e in out["catalog"]} >= {"pcloud", "box", "mega", "koofr"}
