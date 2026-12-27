"""Backup and restore from the web app (Settings → Backup and restore), and its parity with the CLI: the same
archive both ways, password protection, the strict checks on an uploaded archive, who may use it, and that no
secret reaches a log or a response."""
import base64
import io
import json
import logging
import os
import sqlite3
import stat
import tarfile
import threading

import pytest
from fastapi.testclient import TestClient

from chforecast import access, admin_web, backup, cli, db, firstrun, pairing
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from tests.conftest import FakeClassifier, FakeDetector

A = {"X-API-Token": "test-token"}
GO = {"X-Restore-Confirm": "replace-everything"}
PW = "correct horse battery"
RCLONE_SECRET = "pass = obscured-made-up-secret"


@pytest.fixture(autouse=True)
def quick_kdf(monkeypatch):
    monkeypatch.setattr(backup, "SCRYPT_LOG_N", 12)     # the real cost is for real files, not for tests


def seed(s, label="River farm"):
    con = db.init(s.db_path)
    with con:
        con.execute("INSERT INTO properties (name, created_at) VALUES (?, '2026-01-01')", (label,))
        _, key = access.create(con, "Buddy", ["forecast"], "2026-01-01T00:00:00")
    con.close()
    (s.data_dir / "rclone").mkdir(exist_ok=True)
    (s.data_dir / "rclone" / "rclone.conf").write_text(f"[b2]\ntype = b2\n{RCLONE_SECRET}\n")
    return key


@pytest.fixture
def svc(settings, source, monkeypatch):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    seed(settings)
    sv = Service(settings, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    sv.restarts = []
    sv.restart_hook = lambda: sv.restarts.append(1)
    return sv


@pytest.fixture
def client(svc):
    return TestClient(create_app(svc))


def props(s):
    con = sqlite3.connect(s.db_path)
    try:
        return [r[0] for r in con.execute("SELECT name FROM properties ORDER BY property_id")]
    finally:
        con.close()


def download(client, tmp_path, password="", name="gui"):
    r = client.post("/web/api/admin/backup", headers=A, json={"password": password})
    assert r.status_code == 200, r.text
    p = tmp_path / (r.headers["content-disposition"].split('filename="')[1].rstrip('"'))
    p.write_bytes(r.content)
    return p, r


def upload(client, path_or_bytes, password=None, headers=None):
    data = path_or_bytes.read_bytes() if hasattr(path_or_bytes, "read_bytes") else path_or_bytes
    h = {**A, **GO, "Content-Type": "application/octet-stream", **(headers or {})}
    if password is not None:
        h["X-Backup-Password"] = base64.b64encode(password.encode()).decode()
    return client.post("/web/api/admin/restore", headers=h, content=data)


def change_everything(s):
    con = db.connect(s.db_path)
    with con:
        con.execute("INSERT INTO properties (name, created_at) VALUES ('Later', '2026-02-01')")
        con.execute("DELETE FROM share_keys")
    con.close()
    (s.data_dir / "rclone" / "rclone.conf").write_text("[other]\ntype = s3\n")


def tar_of(entries) -> bytes:
    """A .tar.gz from (TarInfo, bytes or None) pairs."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for info, data in entries:
            if data is not None:
                info.size = len(data)
            t.addfile(info, io.BytesIO(data) if data is not None else None)
    return buf.getvalue()


def good_db(tmp_path, version=None) -> bytes:
    p = tmp_path / "made.db"
    p.unlink(missing_ok=True)
    con = db.init(p)
    if version is not None:
        with con:
            con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(version),))
    con.execute("PRAGMA journal_mode = DELETE")
    con.close()
    return p.read_bytes()


# --------------------------------------------------------------------------- download
def test_download_is_the_cli_archive_streamed_and_left_nowhere(client, svc, tmp_path):
    p, r = download(client, tmp_path)
    assert backup.NAME_RE.match(p.name) and p.name.endswith(".tar.gz")
    assert r.headers["cache-control"] == "no-store" and r.headers["content-type"] == "application/octet-stream"
    with tarfile.open(p) as t:
        assert sorted(t.getnames()) == ["BACKUP-INFO.txt", "forecast.db", "rclone/rclone.conf"]
    # nothing kept on the server, and no models even though there might be some
    assert not [x for x in svc.settings.data_dir.iterdir() if x.name.startswith(".backup")]


def test_download_leaves_out_models(client, svc, tmp_path):
    svc.settings.models_dir.mkdir(exist_ok=True)
    (svc.settings.models_dir / "megadetector.onnx").write_bytes(b"m" * 10)
    p, _ = download(client, tmp_path)
    with tarfile.open(p) as t:
        assert not [n for n in t.getnames() if n.startswith("models/")]


def test_protected_download_needs_8_characters(client):
    r = client.post("/web/api/admin/backup", headers=A, json={"password": "short"})
    assert r.status_code == 400 and "8 characters" in r.text and "short" not in r.text
    r = client.post("/web/api/admin/backup", headers=A, json={"password": 12345678})   # not a string: no echo
    assert r.status_code == 400 and "12345678" not in r.text


def test_protected_download_is_encrypted(client, tmp_path):
    p, _ = download(client, tmp_path, PW)
    assert p.name.endswith(".tar.gz.enc") and backup.is_encrypted(p)
    assert RCLONE_SECRET.encode() not in p.read_bytes()
    with pytest.raises(tarfile.TarError):
        tarfile.open(p)


# --------------------------------------------------------------------------- round trips with the CLI
def test_gui_backup_restores_with_the_cli(client, svc, tmp_path, capsys):
    p, _ = download(client, tmp_path)
    change_everything(svc.settings)
    cli.main(["restore", str(p), "--force"])
    assert props(svc.settings) == ["Main property", "River farm"]
    assert "[b2]" in (svc.settings.data_dir / "rclone" / "rclone.conf").read_text()
    con = db.connect(svc.settings.db_path)
    assert [r[0] for r in con.execute("SELECT label FROM share_keys")] == ["Buddy"]       # share keys come back


def test_protected_gui_backup_restores_with_the_cli(client, svc, tmp_path):
    p, _ = download(client, tmp_path, PW)
    change_everything(svc.settings)
    pwf = tmp_path / "pw.txt"
    pwf.write_text("wrong password\n")
    with pytest.raises(SystemExit, match="wrong password"):
        cli.main(["restore", str(p), "--force", "--password-file", str(pwf)])
    assert "Later" in props(svc.settings)                                     # nothing changed
    pwf.write_text(PW + "\n")
    cli.main(["restore", str(p), "--force", "--password-file", str(pwf)])
    assert props(svc.settings) == ["Main property", "River farm"]


def test_cli_backup_restores_in_the_gui_and_restarts(client, svc, tmp_path):
    out, _ = backup.create(svc.settings, str(tmp_path / "cli.tar.gz"))
    change_everything(svc.settings)
    r = upload(client, out)
    assert r.status_code == 200, r.text
    assert r.json()["restarting"] is True and svc.restarts == [1]
    assert r.json()["run"] == client.get("/api/v1/health").json()["run"]        # another one answers after the restart
    assert r.json()["env_token"] is True and r.json()["token_changes"] is False   # the fixture sets API_TOKEN
    pending = backup.pending_path(svc.settings)
    assert pending.is_file() and stat.S_IMODE(pending.stat().st_mode) == 0o600
    assert "Later" in props(svc.settings)                                      # the running server is untouched
    assert backup.apply_pending(svc.settings) == ["forecast.db", "rclone/rclone.conf"]
    assert not pending.exists()
    assert props(svc.settings) == ["Main property", "River farm"]
    assert "[b2]" in (svc.settings.data_dir / "rclone" / "rclone.conf").read_text()
    assert not [x for x in svc.settings.data_dir.iterdir() if x.name.startswith(".restore")]


def test_protected_cli_backup_restores_in_the_gui(client, svc, tmp_path, monkeypatch):
    pwf = tmp_path / "pw.txt"
    pwf.write_text(PW + "\n")
    cli.main(["backup", str(tmp_path / "b"), "--password-file", str(pwf)])
    out = next((tmp_path / "b").iterdir())
    assert out.name.endswith(".tar.gz.enc") and backup.is_encrypted(out)
    change_everything(svc.settings)
    r = upload(client, out)
    assert r.status_code == 400 and r.json()["password"] == "needed"
    r = upload(client, out, "not the password")
    assert r.status_code == 400 and r.json()["password"] == "wrong" and "not the password" not in r.text
    assert not backup.pending_path(svc.settings).exists()
    r = upload(client, out, PW)
    assert r.status_code == 200, r.text
    backup.apply_pending(svc.settings)
    assert props(svc.settings) == ["Main property", "River farm"]


def test_cli_password_rules(svc, tmp_path, monkeypatch):
    pwf = tmp_path / "pw.txt"
    pwf.write_text("short\n")
    with pytest.raises(SystemExit, match="at least 8"):
        cli.main(["backup", str(tmp_path / "b"), "--password-file", str(pwf)])
    pwf.write_text("")
    with pytest.raises(SystemExit, match="empty"):
        cli.main(["backup", str(tmp_path / "b"), "--password-file", str(pwf)])
    monkeypatch.setattr("sys.stdin", io.StringIO(""))                       # no terminal: never hangs on a prompt
    with pytest.raises(SystemExit, match="--password-file"):
        cli.main(["backup", str(tmp_path / "b"), "--encrypt"])
    out, _ = backup.create(svc.settings, str(tmp_path / "p.tar.gz.enc"), password=PW)
    with pytest.raises(SystemExit, match="--password-file"):
        cli.main(["restore", str(out), "--force"])
    monkeypatch.setattr("sys.stdin", io.StringIO(PW + "\n"))
    cli.main(["restore", str(out), "--force", "--password-file", "-"])


def test_cli_prompts_on_a_terminal(svc, tmp_path, monkeypatch):
    class Tty(io.StringIO):
        def isatty(self):
            return True
    monkeypatch.setattr("sys.stdin", Tty())
    answers = iter([PW, PW])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    cli.main(["backup", str(tmp_path / "b"), "--encrypt"])
    out = next((tmp_path / "b").iterdir())
    monkeypatch.setattr("getpass.getpass", lambda prompt="": PW)
    cli.main(["restore", str(out), "--force"])
    answers = iter([PW, PW + "x"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    with pytest.raises(SystemExit, match="don't match"):
        cli.main(["backup", str(tmp_path / "c"), "--encrypt"])


def test_restore_brings_back_the_admin_token_and_says_so(tmp_path, source):
    """A server without API_TOKEN: restoring another server's backup changes the admin token (sign in again)."""
    old = Settings(data_dir=tmp_path / "old", tz="America/Denver", weather_enabled=False)
    old.data_dir.mkdir()
    seed(old)
    old_token = pairing.rotate_token(old)
    out, _ = backup.create(old, str(tmp_path / "old.tar.gz"))
    new = Settings(data_dir=tmp_path / "new", tz="America/Denver", weather_enabled=False)
    sv = Service(new, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    c = TestClient(create_app(sv))
    tok = sv.firstrun.claim("test")
    r = upload(c, out, headers={"X-API-Token": tok})
    assert r.status_code == 200 and r.json()["token_changes"] is True and r.json()["restarting"] is False
    assert old_token not in r.text and tok not in r.text
    backup.apply_pending(new)
    assert pairing.get_token(new) == old_token
    assert firstrun.is_claimed(new)


def test_restore_without_a_token_in_the_backup_keeps_the_current_one(settings, tmp_path):
    seed(settings)
    out, _ = backup.create(settings, str(tmp_path / "b.tar.gz"))             # no api_token file (API_TOKEN set)
    fresh = Settings(data_dir=tmp_path / "new", tz="America/Denver", weather_enabled=False)
    fresh.data_dir.mkdir()
    tok = pairing.rotate_token(fresh)
    backup.restore(fresh, str(out))
    assert pairing.get_token(fresh) == tok


def test_restore_replaces_files_the_backup_doesnt_hold(svc, tmp_path):
    s = svc.settings
    (s.data_dir / "rclone" / "rclone.conf").unlink()
    out, _ = backup.create(s, str(tmp_path / "b.tar.gz"))
    (s.data_dir / "rclone" / "rclone.conf").write_text("[later]\ntype = s3\n")
    (s.data_dir / "rclone" / "ssh").mkdir()
    (s.data_dir / "rclone" / "ssh" / "later.key").write_text("made-up key")
    (s.data_dir / "trained_classifier.json").write_text("{}")
    s.models_dir.mkdir()
    (s.models_dir / "megadetector.onnx").write_bytes(b"m")
    backup.restore(s, str(out), force=True)
    assert not (s.data_dir / "rclone" / "rclone.conf").exists()
    assert not (s.data_dir / "rclone" / "ssh" / "later.key").exists()
    assert not (s.data_dir / "trained_classifier.json").exists()
    assert (s.models_dir / "megadetector.onnx").exists()                      # models are never removed


# --------------------------------------------------------------------------- bad uploads
def test_corrupted_archives_are_turned_down(client, svc, tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "CHUNK", 4096)
    (svc.settings.data_dir / "trained_classifier.json").write_text(json.dumps({"x": os.urandom(16000).hex()}))
    out, _ = backup.create(svc.settings, str(tmp_path / "b.tar.gz"))
    raw = out.read_bytes()
    for bad in (b"just some text, not a backup", b"\x1f\x8b" + os.urandom(500), raw[: len(raw) // 2],
                raw[:200] + bytes([raw[200] ^ 0xFF]) + raw[201:]):
        r = upload(client, bad)
        assert r.status_code == 400, r.text
        assert "damaged" in r.json()["detail"] or "not a CheapHunter" in r.json()["detail"]
    enc, _ = backup.create(svc.settings, str(tmp_path / "e.tar.gz.enc"), password=PW)
    data = enc.read_bytes()
    assert len(data) > 3 * 4096
    mid = len(data) // 2
    for bad in (data[:mid] + bytes([data[mid] ^ 1]) + data[mid + 1:],         # a flipped bit in a later chunk
                data[: backup.HEADER.size + 4096 + 16],                      # cut off after a whole chunk
                data[:-1]):
        r = upload(client, bad, PW)
        assert r.status_code == 400 and "damaged" in r.json()["detail"], r.text
    assert not backup.pending_path(svc.settings).exists()
    assert not [x for x in svc.settings.data_dir.iterdir() if x.name.startswith(".restore")]


def _info(name, kind=tarfile.REGTYPE, **kw):
    i = tarfile.TarInfo(name)
    i.type = kind
    for k, v in kw.items():
        setattr(i, k, v)
    return i


@pytest.mark.parametrize("entry,why", [
    ((_info("../evil"), b"x"), "unexpected"),
    ((_info("/etc/cron.d/evil"), b"x"), "unexpected"),
    ((_info("rclone/../../evil"), b"x"), "unexpected"),
    ((_info("models/../../api_token"), b"x"), "unexpected"),
    ((_info("photos/a.jpg"), b"x"), "unexpected"),
    ((_info("api_token", tarfile.SYMTYPE, linkname="/etc/passwd"), None), "link"),
    ((_info("rclone/rclone.conf", tarfile.LNKTYPE, linkname="forecast.db"), None), "link"),
    ((_info("api_token", tarfile.CHRTYPE, devmajor=1, devminor=3), None), "device"),
    ((_info("rclone/ssh/x.key", tarfile.FIFOTYPE), None), "device"),
    ((_info("rclone", tarfile.DIRTYPE), None), "folder"),
])
def test_unexpected_members_are_turned_down(client, svc, tmp_path, entry, why):
    data = tar_of([(_info("forecast.db"), good_db(tmp_path)), entry])
    before = (svc.settings.data_dir / "rclone" / "rclone.conf").read_text()
    r = upload(client, data)
    assert r.status_code == 400 and "not a CheapHunter" in r.json()["detail"] and why in r.json()["detail"], r.text
    with pytest.raises(backup.BackupError, match="not a CheapHunter"):
        (tmp_path / "x.tar.gz").write_bytes(data)
        backup.restore(svc.settings, str(tmp_path / "x.tar.gz"), force=True)  # the CLI checks the same way
    assert not backup.pending_path(svc.settings).exists()
    assert (svc.settings.data_dir / "rclone" / "rclone.conf").read_text() == before
    assert not (tmp_path.parent / "evil").exists() and not (svc.settings.data_dir.parent / "evil").exists()


def test_other_archive_problems(client, tmp_path):
    db_bytes = good_db(tmp_path)
    cases = [
        (tar_of([(_info("api_token"), b"tok")]), "no forecast.db"),
        (tar_of([(_info("forecast.db"), db_bytes), (_info("forecast.db"), db_bytes)]), "twice"),
        (tar_of([(_info("forecast.db"), b"not a database at all" * 100)]), "damaged"),
        (tar_of([(_info("forecast.db"), good_db(tmp_path, version=99))]), "newer version"),
    ]
    for data, why in cases:
        r = upload(client, data)
        assert r.status_code == 400 and why in r.json()["detail"], (why, r.text)


def test_oversized_upload(client, svc, monkeypatch):
    monkeypatch.setattr(admin_web, "MAX_UPLOAD", 1000)
    r = upload(client, b"x" * 2000)                                           # told by Content-Length
    assert r.status_code == 413

    def chunks():                                                             # or not told: counted as it comes
        for _ in range(10):
            yield b"y" * 500
    r = client.post("/web/api/admin/restore", headers={**A, **GO}, content=chunks())
    assert r.status_code == 413
    assert not [x for x in svc.settings.data_dir.iterdir() if x.name.startswith(".restore")]


def test_restore_needs_the_confirm_and_a_file(client):
    r = client.post("/web/api/admin/restore", headers=A, content=b"x")
    assert r.status_code == 400 and "replaces everything" in r.text
    assert upload(client, b"").status_code == 400
    r = upload(client, b"x", headers={"X-Backup-Password": "%%%not base64"})
    assert r.status_code == 400 and "password" in r.text


# --------------------------------------------------------------------------- who may
def test_auth_matrix(client, svc, tmp_path):
    out, _ = backup.create(svc.settings, str(tmp_path / "b.tar.gz"))
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    share = {"Authorization": "Bearer " + k["token"]}
    for h, code in (({}, 401), ({"X-API-Token": "wrong"}, 401), (share, 403)):
        assert client.post("/web/api/admin/backup", headers=h, json={}).status_code == code
        r = client.post("/web/api/admin/restore", headers={**h, **GO}, content=out.read_bytes())
        assert r.status_code == code
    assert not backup.pending_path(svc.settings).exists()
    assert client.post("/web/api/admin/backup", headers=A, json={}).status_code == 200


def test_unclaimed_server_gets_503_until_claimed(tmp_path, source):
    s = Settings(data_dir=tmp_path, tz="America/Denver", weather_enabled=False)
    sv = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    c = TestClient(create_app(sv))
    assert c.post("/web/api/admin/backup", json={}).status_code == 503
    assert c.post("/web/api/admin/restore", headers=GO, content=b"x").status_code == 503
    # right after the claim (the setup wizard's "Restore from a backup") it's an ordinary admin call
    other = tmp_path / "other"
    other.mkdir()
    o = Settings(data_dir=other, tz="America/Denver", weather_enabled=False)
    seed(o)
    out, _ = backup.create(o, str(tmp_path / "o.tar.gz"))
    tok = sv.firstrun.claim("test")
    assert upload(c, out, headers={"X-API-Token": tok}).status_code == 200


# --------------------------------------------------------------------------- secrets
def test_no_secrets_in_logs_or_responses(client, svc, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    p, r = download(client, tmp_path, PW)
    texts = [json.dumps(dict(r.headers))]
    for pw in ("wrong one here", PW):
        r = upload(client, p, pw)
        texts.append(r.text + json.dumps(dict(r.headers)))
    backup.apply_pending(svc.settings)
    r = client.post("/web/api/admin/backup", headers=A, json={"password": "tiny"})
    texts.append(r.text)
    everything = caplog.text + "\n".join(texts)
    for secret in (PW, "wrong one here", "tiny", "test-token", RCLONE_SECRET, "obscured-made-up-secret"):
        assert secret not in everything, secret
    assert "restored a backup from the web app" in caplog.text


# --------------------------------------------------------------------------- consistent while written to
def test_gui_snapshot_while_the_database_is_written_to(client, svc, tmp_path):
    w = db.connect(svc.settings.db_path)
    with w:
        w.execute("CREATE TABLE t (i INTEGER)")
    stop, held = threading.Event(), threading.Event()

    def writer():
        i = 0
        while not stop.is_set():
            with w:
                w.execute("INSERT INTO t VALUES (?)", (i,))
                held.set()
                w.execute("INSERT INTO t VALUES (?)", (i,))
            i += 1

    th = threading.Thread(target=writer)
    th.start()
    try:
        held.wait(5)
        counts = []
        for n in range(4):
            (tmp_path / f"d{n}").mkdir()
            p, _ = download(client, tmp_path / f"d{n}")
            with tarfile.open(p) as t:
                t.extract("forecast.db", tmp_path / f"x{n}", filter="data")
            c = sqlite3.connect(tmp_path / f"x{n}" / "forecast.db")
            assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert c.execute("SELECT count(*) FROM (SELECT i FROM t GROUP BY i HAVING count(*) != 2)").fetchone()[0] == 0
            counts.append(c.execute("SELECT count(*) FROM t").fetchone()[0])
            c.close()
    finally:
        stop.set()
        th.join()
        w.close()
    assert counts[-1] > 0 and all(k % 2 == 0 for k in counts)


def test_apply_pending_with_a_bad_file_starts_anyway(svc, caplog):
    backup.pending_path(svc.settings).write_bytes(b"garbage")
    assert backup.apply_pending(svc.settings) is None
    assert not backup.pending_path(svc.settings).exists()
    assert "nothing was changed" in caplog.text
    assert props(svc.settings) == ["Main property", "River farm"]


def test_serve_applies_a_pending_restore_first(svc, tmp_path, monkeypatch):
    out, _ = backup.create(svc.settings, str(tmp_path / "b.tar.gz"))
    change_everything(svc.settings)
    upload(TestClient(create_app(svc)), out)
    seen = {}

    class Stop(Exception):
        pass

    def fake_service(s):
        seen["props"] = props(s)
        raise Stop
    monkeypatch.setattr(cli, "_service", fake_service)
    with pytest.raises(Stop):
        cli.main(["serve"])
    assert seen["props"] == ["Main property", "River farm"]


def test_restore_messages_are_whole_sentences_and_the_sign_in_says_which_key():
    """A refusal's reason ends with a period before "Nothing on this server was changed."; and after a restore that
    changes the key, the sign-in (which the page's own refreshes can bring up first) says which key to use."""
    import shutil
    import subprocess
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
    js, app = (web / "backup.js").read_text(), (web / "app.js").read_text()
    assert js.count('+ sentence(m) + " Nothing on this server was changed."') == 2 and '+ m + " Nothing' not in js
    line = next(x for x in js.splitlines() if x.startswith("const sentence = "))
    if shutil.which("node"):
        out = subprocess.run(["node", "-e", line + 'console.log(sentence("it is damaged") + "|" + sentence("Try again!"))'],
                             capture_output=True, text=True, check=True).stdout.strip()
        assert out == "it is damaged.|Try again!"
    assert "if (b.token_changes) SIGN_IN = " in js and "the server this backup came from" in js
    login = next(x for x in app.splitlines() if x.startswith("function showLogin()"))
    assert "window.chfBackup.signInNote()" in login and "window.chfBackup.signInNote(true); start();" in app


def test_the_page_reopens_after_a_restart_too_quick_to_see():
    """The health answer names the run of the server: another one than the run that took the backup means it's back, even
    when it was never seen away. A server that doesn't say (or an answer that's junk): away and back, or 30 seconds."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    if not shutil.which("node"):
        pytest.skip("no node")
    js = (Path(__file__).resolve().parents[1] / "src/chforecast/webapp/backup.js").read_text()
    fn = js[js.index("async function waitForRestart("):js.index("function bindRestore(")]
    node = fn + """
async function run(answers, id) {
  let now = 0, n = 0; const location = {href: ""}, msg = {};
  const f = new Function("sleep", "T", "location", "Date", fnText + "; return waitForRestart;")(async ms => { now += ms; },
    {send: async () => { const a = answers[Math.min(n++, answers.length - 1)]; if (a === "down") throw new Error("x"); return a; }}, location, {now: () => now});
  await f(msg, false, id);
  return location.href ? now : -1;
}
(async () => console.log(JSON.stringify([await run([{run: "a"}, {run: "a"}, {run: "b"}], "a"), await run([{run: "a"}, "down", {run: "b"}], "a"),
  await run([{run: "a"}], "a"), await run([{ok: true}], "a"), await run([{run: "b"}], undefined), await run([null, "down", null], "a"), await run(["down"], "a")])))();
"""
    out = subprocess.run(["node", "-e", "const fnText = " + json.dumps(fn) + ";" + node], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [4500, 4500, 31500, 31500, 31500, 4500, -1]
    assert "waitForRestart(msg, b.token_changes, b.run)" in js
