"""CLI commands use the settings saved in the web app, exactly as the server does (settings_store.load_settings)."""
import sqlite3

import pytest

from chforecast import cli, db, pairing, settings_store
from chforecast.config import Settings
from chforecast.service import Service

from .conftest import FakeClassifier, FakeDetector, FakeSource

SAVED_URL = "https://saved.example.com"
SAVED_TZ = "America/Chicago"
ENV_NAMES = list(settings_store.EDITABLE.values()) + ["API_TOKEN", "MODELS_DIR", "BACKUP_DIR"]


@pytest.fixture
def no_env(tmp_path, monkeypatch):
    """A zero-env-var install: only DATA_DIR, as the image sets it."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def save(data_dir, **changes):
    con = db.init(Settings(data_dir=data_dir).db_path)
    with con:
        settings_store.save(con, changes)
    con.close()


@pytest.fixture
def saved(no_env):
    """Setup done in the web app: PUBLIC_URL and TZ saved in the database, an owner token on disk."""
    save(no_env, public_url=SAVED_URL, tz=SAVED_TZ)
    pairing.rotate_token(Settings(data_dir=no_env))
    return no_env


COMMANDS = {
    "pair": ["pair"], "share": ["share", "list"], "setup-link": ["setup-link"], "status": ["status"],
    "retry": ["retry"], "backup": ["backup"], "restore": ["restore", "x.tar.gz"], "recount": ["recount"],
}


@pytest.mark.parametrize("cmd", sorted(COMMANDS))
def test_every_command_gets_the_saved_settings(saved, monkeypatch, cmd):
    seen = []
    fn = "cmd_" + cmd.replace("-", "_")
    monkeypatch.setattr(cli, fn, lambda s, a: seen.append(s))
    cli.main(COMMANDS[cmd])
    assert seen[0].public_url == SAVED_URL and seen[0].tz == SAVED_TZ


def test_run_once_gets_the_saved_settings(saved, monkeypatch, capsys):
    built = []

    def service(s):
        built.append(Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=FakeSource()))
        return built[0]
    monkeypatch.setattr(cli, "_service", service)
    cli.main(["run-once"])
    assert built[0].settings.public_url == SAVED_URL and built[0].settings.tz == SAVED_TZ


def test_pair_shows_qr_with_saved_public_url(saved, capsys):
    # regression: `chforecast pair` read only the environment and said PUBLIC_URL was not set
    cli.main(["pair"])
    out = capsys.readouterr()
    assert pairing.NOT_SET not in out.err and f"URL:   {SAVED_URL}" in out.out


def test_share_create_uses_saved_settings(saved, capsys):
    cli.main(["share", "create", "Neighbor"])
    out = capsys.readouterr().out
    assert f"URL: {SAVED_URL}" in out and "PUBLIC_URL not set" not in out


def test_saved_settings_win_over_env_like_the_server(saved, monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://env.example.com")
    monkeypatch.setenv("TZ", "America/New_York")
    monkeypatch.setenv("LAT", "40.5")
    monkeypatch.setenv("LON", "-108.45")         # both: half a location is no location (config.from_env)
    s = settings_store.load_settings()
    assert (s.public_url, s.tz, s.lat) == (SAVED_URL, SAVED_TZ, 40.5)    # saved wins; unsaved keys from .env
    svc = Service(Settings.from_env(), detector=FakeDetector(), classifier=FakeClassifier(), source=FakeSource())
    assert settings_store.snapshot(svc.settings) == settings_store.snapshot(s)
    assert svc.env_settings.public_url == "https://env.example.com"       # the server still knows .env for "reset"


def test_no_database_means_env_only(no_env, monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://env.example.com")
    s = settings_store.load_settings()
    assert s.public_url == "https://env.example.com" and not s.db_path.exists()   # nothing created


def test_unreadable_database_falls_back_to_env(no_env, monkeypatch, caplog):
    (no_env / "forecast.db").write_bytes(b"not a database" * 100)
    monkeypatch.setenv("TZ", "America/New_York")
    assert settings_store.load_settings().tz == "America/New_York"
    assert "using .env only" in caplog.text


def test_locked_database_falls_back_to_env(saved, monkeypatch):
    monkeypatch.setattr(settings_store, "READ_TIMEOUT", 0.1)
    holder = sqlite3.connect(saved / "forecast.db")
    holder.execute("PRAGMA locking_mode = EXCLUSIVE")
    holder.execute("BEGIN EXCLUSIVE")
    holder.execute("INSERT INTO meta (key, value) VALUES ('lock', '1')")
    try:
        assert settings_store.load_settings().public_url == ""
    finally:
        holder.rollback()
        holder.close()
    assert settings_store.load_settings().public_url == SAVED_URL


def test_backup_and_restore_with_a_broken_database(saved, tmp_path, capsys):
    out = tmp_path / "b.tar.gz"
    cli.main(["backup", str(out)])
    (saved / "forecast.db").write_bytes(b"broken" * 100)
    cli.main(["restore", str(out), "--force"])               # a broken database doesn't stop the restore
    assert settings_store.load_settings().public_url == SAVED_URL
    capsys.readouterr()


def test_restore_without_a_database(no_env, tmp_path, capsys):
    src = tmp_path / "src"
    save(src, public_url=SAVED_URL)
    pairing.rotate_token(Settings(data_dir=src))
    out = tmp_path / "b.tar.gz"
    from chforecast import backup
    backup.create(Settings(data_dir=src), str(out))
    cli.main(["restore", str(out)])
    assert settings_store.load_settings().public_url == SAVED_URL
