"""chforecast backup / restore: consistent while another connection writes, rotation, what is in the archive."""
import os
import sqlite3
import stat
import tarfile
import threading
from datetime import datetime

import pytest

from chforecast import backup, cli, db


@pytest.fixture
def env(settings, monkeypatch):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    con = db.init(settings.db_path)
    with con:
        con.execute("INSERT INTO properties (name, created_at) VALUES ('River farm', '2026-01-01')")
    con.close()
    (settings.data_dir / "api_token").write_text("tok\n")
    (settings.data_dir / "rclone").mkdir()
    (settings.data_dir / "rclone" / "rclone.conf").write_text("[b2]\ntype = b2\n")
    (settings.data_dir / "thumbs").mkdir()
    (settings.data_dir / "thumbs" / "1.jpg").write_bytes(b"x")
    (settings.models_dir).mkdir()
    (settings.models_dir / "detector.onnx").write_bytes(b"m" * 10)
    return settings


def names(p):
    with tarfile.open(p) as t:
        return sorted(t.getnames())


def test_backup_default_location_contents_and_mode(env, capsys):
    cli.main(["backup"])
    files = list((env.data_dir / "backups").iterdir())
    assert len(files) == 1 and backup.NAME_RE.match(files[0].name)
    assert names(files[0]) == ["BACKUP-INFO.txt", "api_token", "forecast.db", "rclone/rclone.conf"]
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600        # holds the token and cloud sign-ins
    assert "backup written" in capsys.readouterr().out
    assert not [p for p in (env.data_dir / "backups").iterdir() if p.name.startswith(".")]   # no leftovers


def test_backup_to_file_dir_env_and_models(env, tmp_path, monkeypatch):
    out = tmp_path / "x" / "mine.tar.gz"
    cli.main(["backup", str(out), "--models"])
    assert "models/detector.onnx" in names(out)
    env.backup_dir = tmp_path / "elsewhere"
    cli.main(["backup"])
    assert len(list((tmp_path / "elsewhere").iterdir())) == 1


def test_backup_dir_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    assert cli.Settings.from_env().backup_dir == tmp_path / "backups"
    monkeypatch.setenv("BACKUP_DIR", "/mnt/b")
    assert str(cli.Settings.from_env().backup_dir) == "/mnt/b"


def test_backup_db_copy_is_standalone_and_complete(env, tmp_path):
    out, _ = backup.create(env, str(tmp_path / "b.tar.gz"))
    with tarfile.open(out) as t:
        t.extract("forecast.db", tmp_path / "x")
    con = sqlite3.connect(tmp_path / "x" / "forecast.db")
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert [r[0] for r in con.execute("SELECT name FROM properties ORDER BY property_id")] == ["Main property",
                                                                                            "River farm"]


def test_backup_while_another_connection_writes(env, tmp_path):
    """A writer commits rows in pairs; every snapshot must contain whole pairs (a consistent read transaction)."""
    w = db.connect(env.db_path)
    with w:
        w.execute("CREATE TABLE t (i INTEGER)")
    stop = threading.Event()
    held = threading.Event()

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
        for n in range(5):
            out, _ = backup.create(env, str(tmp_path / f"b{n}.tar.gz"))
            with tarfile.open(out) as t:
                t.extract("forecast.db", tmp_path / f"x{n}")
            c = sqlite3.connect(tmp_path / f"x{n}" / "forecast.db")
            assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            k = c.execute("SELECT count(*) FROM t").fetchone()[0]
            assert k % 2 == 0
            assert c.execute("SELECT count(*) FROM (SELECT i FROM t GROUP BY i HAVING count(*) != 2)").fetchone()[0] == 0
            counts.append(k)
            c.close()
    finally:
        stop.set()
        th.join()
    assert counts[-1] > 0


def test_keep_rotates_only_our_files(env, tmp_path):
    d = tmp_path / "bk"
    d.mkdir()
    (d / "notes.txt").write_text("mine")
    (d / "forecast-backup-old.tar.gz").write_text("not our name pattern")
    for day in (1, 2, 3):
        backup.create(env, str(d / f"forecast-backup-2026010{day}-120000.tar.gz"))
    out, removed = backup.create(env, str(d), keep=2)
    left = sorted(p.name for p in d.iterdir())
    assert [p.name for p in removed] == ["forecast-backup-20260101-120000.tar.gz",
                                         "forecast-backup-20260102-120000.tar.gz"]
    assert left == sorted(["notes.txt", "forecast-backup-old.tar.gz", "forecast-backup-20260103-120000.tar.gz",
                           out.name])
    with pytest.raises(backup.BackupError):
        backup.create(env, str(d), keep=0)


def test_same_second_gets_unique_name(env, tmp_path):
    now = datetime(2026, 1, 1, 12, 0, 0)
    a = backup.target_path(env, str(tmp_path), now)
    a.write_text("x")
    b = backup.target_path(env, str(tmp_path), now)
    assert a != b and backup.NAME_RE.match(b.name)


def test_no_database_is_a_clear_error(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    with pytest.raises(SystemExit, match="no database"):
        cli.main(["backup", str(tmp_path / "b.tar.gz")])


def test_restore_round_trip_removes_stale_wal(env, tmp_path, capsys):
    out, _ = backup.create(env, str(tmp_path / "b.tar.gz"))
    con = db.connect(env.db_path)
    with con:
        con.execute("INSERT INTO properties (name, created_at) VALUES ('Later', '2026-02-01')")
    con.close()
    (env.data_dir / "api_token").write_text("changed\n")
    with pytest.raises(SystemExit, match="--force"):
        cli.main(["restore", str(out)])
    Path = type(env.db_path)
    Path(str(env.db_path) + "-wal").write_bytes(b"stale")
    cli.main(["restore", str(out), "--force"])
    assert not Path(str(env.db_path) + "-wal").exists()
    con = db.init(env.db_path)
    assert [r[0] for r in con.execute("SELECT name FROM properties ORDER BY property_id")] == ["Main property",
                                                                                            "River farm"]
    assert (env.data_dir / "api_token").read_text() == "tok\n"
    assert stat.S_IMODE((env.data_dir / "api_token").stat().st_mode) == 0o600
    assert (env.data_dir / "rclone" / "rclone.conf").read_text().startswith("[b2]")
    assert "API_TOKEN is set" in capsys.readouterr().err     # the fixture sets API_TOKEN


def test_restore_into_empty_data_dir(env, tmp_path, settings):
    out, _ = backup.create(env, str(tmp_path / "b.tar.gz"), models=True)
    fresh = type(settings)(data_dir=tmp_path / "new")
    got = backup.restore(fresh, str(out))
    assert "forecast.db" in got and (fresh.models_dir / "detector.onnx").read_bytes() == b"m" * 10


def test_restore_rejects_foreign_archive(env, tmp_path):
    bad = tmp_path / "bad.tar.gz"
    evil = tmp_path / "evil"
    evil.write_text("x")
    with tarfile.open(bad, "w:gz") as t:
        t.add(evil, "../evil")
    with pytest.raises(backup.BackupError, match="not a CheapHunter"):
        backup.restore(env, str(bad), force=True)
    with tarfile.open(bad, "w:gz") as t:
        t.add(evil, "api_token")
    with pytest.raises(backup.BackupError, match="no forecast.db"):
        backup.restore(env, str(bad), force=True)
    assert os.path.exists(env.db_path)


def test_keep_orders_same_second_suffixes(env, tmp_path):
    # regression: sorting by name put "...-120000-1" before "...-120000", so --keep deleted the newer one
    d = tmp_path / "bk"
    now = datetime(2026, 1, 1, 12, 0, 0)
    for _ in range(3):
        p = backup.target_path(env, str(d), now)
        d.mkdir(exist_ok=True)
        p.write_text("x")
    removed = backup.rotate(d, 2)
    assert [p.name for p in removed] == ["forecast-backup-20260101-120000.tar.gz"]


def test_new_backup_dir_is_private_even_with_umask_0(env, tmp_path):
    # regression: `docker compose exec` runs with umask 0, which made /data/backups world-writable
    old = os.umask(0)
    try:
        out, _ = backup.create(env, str(tmp_path / "new" / "deeper"))
    finally:
        os.umask(old)
    assert stat.S_IMODE(out.parent.stat().st_mode) == 0o700
    with tarfile.open(out) as t:
        assert {m.mode for m in t.getmembers()} == {0o600} and {m.uid for m in t.getmembers()} == {os.getuid()}


def test_cli_raises_umask_0(env, monkeypatch):
    old = os.umask(0)
    try:
        cli.main(["status"])
        assert os.umask(0o022) == 0o022
    finally:
        os.umask(old)


def test_sftp_keys_are_backed_up_and_restored_private(env, tmp_path, settings):
    """SFTP sources keep their trusted host key and private key in rclone/ssh: a restore must bring them back."""
    ssh = env.data_dir / "rclone" / "ssh"
    ssh.mkdir()
    (ssh / "nas.key").write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n")
    (ssh / "nas.known_hosts").write_text("nas ssh-ed25519 AAAAfake\n")
    (ssh / "stray.txt").write_text("not ours")
    out, _ = backup.create(env, str(tmp_path / "b.tar.gz"))
    assert {"rclone/ssh/nas.key", "rclone/ssh/nas.known_hosts"} <= set(names(out))
    assert "rclone/ssh/stray.txt" not in names(out)
    fresh = type(settings)(data_dir=tmp_path / "new")
    backup.restore(fresh, str(out))
    key = fresh.data_dir / "rclone" / "ssh" / "nas.key"
    assert key.read_text().startswith("-----BEGIN") and stat.S_IMODE(key.stat().st_mode) == 0o600
    assert stat.S_IMODE(key.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE((fresh.data_dir / "rclone").stat().st_mode) == 0o700


def test_sftp_login_and_host_key_are_backed_up(tmp_path):
    """The SFTP inbox keeps its host key (so phones don't warn after a restore) and its login."""
    from chforecast import backup, db, sftp
    from chforecast.config import Settings
    s = Settings(data_dir=tmp_path / "a", api_token="x")
    db.init(s.db_path).close()
    login = sftp.Login(s.data_dir)
    login.set_password()
    fp = sftp.fingerprint(s.data_dir)
    out = tmp_path / "b.tar.gz"
    backup.write_archive(s, out)
    t = Settings(data_dir=tmp_path / "c", api_token="x")
    backup.restore(t, str(out))
    assert sftp.fingerprint(t.data_dir) == fp and sftp.Login(t.data_dir).has_password()
    assert oct((t.data_dir / "sftp").stat().st_mode)[-3:] == "700"
