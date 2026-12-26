"""Backups and merges that are empty, odd or from somewhere else (bad-data sweep), beyond the damaged archives in
test_backup_web: never a 500, always a plain reason; and a backup whose settings an older server or a hand edit
left broken restores, then starts with those settings skipped. Made-up data only."""
import base64
import io
import sqlite3
import tarfile
from dataclasses import fields

import pytest
from fastapi.testclient import TestClient

from chforecast import backup, db, settings_store
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from tests.test_backup_web import A, _info, client, good_db, quick_kdf, svc, tar_of, upload  # noqa: F401

MERGE = "/web/api/admin/merge/check"


@pytest.mark.parametrize("body", [b"", b"\x00", b"PK\x03\x04", b"\x1f\x8b", b"{}", b"x" * 70000])
def test_empty_or_tiny_files_are_not_a_backup(client, svc, body):
    r = upload(client, body)
    assert r.status_code == 400 and r.json()["detail"].strip(), r.text
    assert not backup.pending_path(svc.settings).exists()
    r = client.post(MERGE, headers={**A, "Content-Type": "application/octet-stream"}, content=body)
    assert r.status_code == 400 and r.json()["detail"].strip(), r.text


@pytest.mark.parametrize("pw", ["!!!not base64", base64.b64encode(b"\xff\xfe").decode(), "\u00e9"])
def test_a_password_that_cant_be_read(client, pw):
    h = {**A, "X-Restore-Confirm": "replace-everything", "X-Backup-Password": pw}
    r = client.post("/web/api/admin/restore", headers={k: v.encode("utf-8") for k, v in h.items()}, content=b"x")
    assert r.status_code == 400 and "password" in r.json()["detail"], r.text
    r = client.post(MERGE, headers={k: v.encode("utf-8") for k, v in h.items()}, content=b"x")
    assert r.status_code == 400 and "password" in r.json()["detail"], r.text


def test_a_database_from_another_program_is_turned_down(client, svc, tmp_path):
    p = tmp_path / "other.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE notes (x)")
    con.commit()
    con.close()
    r = upload(client, tar_of([(_info("forecast.db"), p.read_bytes())]))
    assert r.status_code == 400 and r.json()["detail"].strip(), r.text
    assert not backup.pending_path(svc.settings).exists()


def test_an_odd_token_in_the_backup_is_no_crash(client, svc, tmp_path):
    data = tar_of([(_info("forecast.db"), good_db(tmp_path)), (_info("api_token"), "t\u00e9st-\U0001f98c".encode())])
    r = upload(client, data)
    assert r.status_code < 500, r.text


def test_bad_settings_inside_a_backup_restore_then_are_skipped(svc, tmp_path, source, caplog):
    p = tmp_path / "made.db"
    con = db.init(p)
    with con:
        for k, v in (("poll_minutes", "null"), ("tz", '"Mars/Base"'), ("lat", "500"), ("lon", '"west"'),
                     ("camera_clock", "7"), ("visit_gap_minutes", '"ten"')):
            con.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (k, v))
    con.execute("PRAGMA journal_mode = DELETE")
    con.close()
    c = TestClient(create_app(svc))
    r = upload(c, tar_of([(_info("forecast.db"), p.read_bytes())]))
    assert r.status_code == 200, r.text
    assert backup.apply_pending(svc.settings) is not None
    caplog.set_level("WARNING")
    s = svc.settings
    fresh = Settings(**{f.name: getattr(s, f.name) for f in fields(Settings)})
    env = Settings(**{f.name: getattr(s, f.name) for f in fields(Settings)})
    sv = Service(fresh, detector=None, classifier=None, source=source)
    for k in ("poll_minutes", "tz", "lat", "lon", "camera_clock", "visit_gap_minutes"):
        assert getattr(sv.settings, k) == getattr(env, k), k
        assert k in caplog.text
    sv.poll_once()
    sv.work_once()
    assert TestClient(create_app(sv)).get("/api/v1/status", headers=A).status_code == 200
    assert settings_store.load(sv.reader()) == {}


def test_a_tar_with_only_folders_or_nothing(client):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz"):
        pass
    for data in (buf.getvalue(), tar_of([(_info("models", tarfile.DIRTYPE), None)])):
        r = upload(client, data)
        assert r.status_code == 400 and r.json()["detail"].strip(), r.text
