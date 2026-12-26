"""Bring in results from another server (merge.py, Settings → Backup and restore, `chforecast merge-results`): only
results are taken, matched by path and size, never secrets or settings; preview before apply; running it twice
changes nothing; an older backup is migrated first; and it is safe while the worker is processing."""
import base64
import io
import json
import sqlite3
import tarfile
import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import access, backup, cli, db, merge, pipeline, recount, settings_store
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from tests.conftest import FakeClassifier, FakeDetector, FakeSource
from tests.oldschema import drop_columns

A = {"X-API-Token": "test-token"}
PW = "correct horse battery"
T0 = datetime(2026, 10, 3, 6, 0)
OTHER_SECRET = "pass = obscured-other-server-secret"


@pytest.fixture(autouse=True)
def quick_kdf(monkeypatch):
    monkeypatch.setattr(backup, "SCRYPT_LOG_N", 12)


def photos_of(n=6, prefix="", cam_folder=None):
    """Made-up photos: n date-folder photos (camera 'main') and, with cam_folder, n more in a camera folder."""
    src = FakeSource()
    for i in range(n):
        src.add(f"{prefix}10-03-2026/IMG_{i:04d}.JPG", T0 + timedelta(minutes=7 * i))
    if cam_folder:
        for i in range(n):
            src.add(f"{prefix}{cam_folder}/IMG_{i:04d}.JPG", T0 + timedelta(hours=3, minutes=7 * i), color=(60, 90, 30))
    return src


def server(tmp_path, name, src, token="test-token"):
    d = tmp_path / name
    d.mkdir()
    s = Settings(data_dir=d, source="local:" + str(d / "photos"), tz="America/Denver", weather_enabled=False,
                 api_token=token)
    sv = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=src)
    pick_top(sv)
    return sv


def pick_top(sv):
    """The owner picked a camera for the date folders at the top (else they wait for one: pipeline.main_waits)."""
    with sv.writer() as con:
        con.execute("INSERT OR IGNORE INTO folder_cameras (source_id, folder, camera, read) VALUES (1, '/', NULL, 1)")


def processed_backup(tmp_path, src, password=PW, embed=True, extra=None):
    """The other server: processes everything, gets its own secrets and settings, and makes a backup."""
    sv = server(tmp_path, "other", src, token="other-server-token")
    sv.poll_once()
    sv.work_once()
    con = sv.reader()
    with con:
        if embed:
            for (did,) in con.execute("SELECT det_id FROM detections").fetchall():
                con.execute("INSERT INTO embeddings VALUES (?, ?)", (did, bytes([did % 256]) * 1024))
        access.create(con, "Other's friend", ["forecast", "activity"], "2026-01-01T00:00:00")
        settings_store.save(con, {"min_animal_conf": 0.7})
        db.set_meta(con, "setup_claimed", json.dumps({"how": "other", "at": "2026-01-01T00:00:00"}))
        con.execute("UPDATE cameras SET name = 'Other name', lat = 33.3, lon = -108.4 WHERE camera = 'main'")
        if extra:
            extra(con)
    d = sv.settings.data_dir
    (d / "rclone").mkdir(exist_ok=True)
    (d / "rclone" / "rclone.conf").write_text(f"[nas]\ntype = sftp\n{OTHER_SECRET}\n")
    (d / "rclone" / "ssh").mkdir(exist_ok=True)
    (d / "rclone" / "ssh" / "nas.key").write_text("made-up-private-key\n")
    (d / "api_token").write_text("other-server-token\n")
    out, _ = backup.create(sv.settings, str(tmp_path / ("b.tar.gz.enc" if password else "b.tar.gz")),
                           password=password)
    return sv, out


def dump(path):
    con = sqlite3.connect(path)
    try:
        return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("photos", "detections", "embeddings", "sightings", "visits", "cameras", "properties",
                          "share_keys", "settings")}
    finally:
        con.close()


def bring_in(s, staged, add_unseen=False):
    """merge.apply, then the whole recount that follows it (service.py, cli.py): the animals are counted there."""
    res = merge.apply(s, staged, add_unseen=add_unseen)
    con = db.connect(s.db_path)
    recount.recount(con, s)
    con.close()
    return res


def stage(s, f, password=PW):
    p = s.data_dir / ".merge-test.db"
    merge.open_file(s, f, password, p)
    return p


def counts(con):
    return dict(con.execute("SELECT status, count(*) FROM photos GROUP BY status").fetchall())


# --------------------------------------------------------------------------- the core
def test_preview_then_apply_brings_in_the_results(tmp_path):
    other, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"))
    me = server(tmp_path, "me", photos_of(cam_folder="ridge"))
    me.poll_once()
    staged = stage(me.settings, f)
    before = dump(me.settings.db_path)
    pv = merge.preview(me.settings, staged)
    assert pv["match"] == 12 and pv["already"] == pv["unseen"] == pv["different"] == 0
    assert pv["path_change"] is None and pv["cameras_to_add"] == []
    assert pv["camera_locations_to_fill"] == ["main"]
    assert dump(me.settings.db_path) == before                  # the preview changes nothing
    res = bring_in(me.settings, staged)
    assert res["merged"] == 12 and res["boxes"] == 12 and res["embeddings"] == 12
    con = me.reader()
    assert counts(con) == {"done": 12}
    mine, theirs = dump(me.settings.db_path), dump(other.settings.db_path)
    key = lambda rows: sorted((r[3], r[4], r[5], r[6], r[7], r[8]) for r in rows)   # ts, camera, label, count...
    assert key(mine["sightings"]) == key(theirs["sightings"])
    assert [r[2:] for r in mine["visits"]] == [r[2:] for r in theirs["visits"]]
    # this server's camera keeps its name; its location, unknown here, is filled in
    cam = con.execute("SELECT name, lat FROM cameras WHERE camera = 'main'").fetchone()
    assert cam["name"] == "Main camera" and cam["lat"] == 33.3
    assert json.loads(db.get_meta(con, "last_merge"))["merged"] == 12
    # nothing is left for the worker: no photo would be processed again
    assert pipeline.next_queued(con) is None


def test_never_imports_secrets_settings_or_setup_state(tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    me = server(tmp_path, "me", photos_of())
    me.poll_once()
    con = me.reader()
    with con:
        _, my_key = access.create(con, "Mine", ["forecast"], "2026-01-01T00:00:00")
    (me.settings.data_dir / "api_token").write_text("my-own-token\n")
    before = dump(me.settings.db_path)
    meta_before = dict(con.execute("SELECT key, value FROM meta").fetchall())
    merge.apply(me.settings, stage(me.settings, f))
    after = dump(me.settings.db_path)
    for t in ("share_keys", "settings", "properties"):
        assert after[t] == before[t], t
    meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
    assert set(meta) - set(meta_before) <= {"last_merge", "counts_changed_at"}
    assert "setup_claimed" not in meta
    d = me.settings.data_dir
    assert (d / "api_token").read_text() == "my-own-token\n"
    assert not (d / "rclone" / "rclone.conf").exists() and not (d / "rclone" / "ssh").exists()
    assert not list(d.glob(".merge-*")) or [p.name for p in d.glob(".merge-*")] == [".merge-test.db"]
    staged = sqlite3.connect(d / ".merge-test.db")
    for table in merge.DROPPED:
        assert staged.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
    assert [r[0] for r in staged.execute("SELECT key FROM meta")] == ["schema_version"]
    staged.close()
    leftovers = [p for p in d.rglob("*") if p.is_file() and (OTHER_SECRET in p.read_bytes().decode(errors="ignore")
                                                           or b"other-server-token" in p.read_bytes())]
    assert leftovers == []


def test_matching_skips_what_isnt_the_same_file(tmp_path):
    _, f = processed_backup(tmp_path, photos_of(n=8))
    mine = photos_of(n=8)
    mine.files["10-03-2026/IMG_0001.JPG"] += b"\0"               # a different file at the same path
    del mine.files["10-03-2026/IMG_0002.JPG"]                    # not here (yet)
    me = server(tmp_path, "me", mine)
    me.poll_once()
    con = me.reader()
    with con:                                                    # processed here already: kept as it is
        con.execute("UPDATE photos SET status = 'done', ts = '2026-10-03T06:21:00' WHERE path LIKE '%IMG_0003.JPG'")
    staged = stage(me.settings, f)
    pv = merge.preview(me.settings, staged)
    assert (pv["match"], pv["different"], pv["unseen"], pv["already"]) == (5, 1, 1, 1)
    res = merge.apply(me.settings, staged)
    assert res["merged"] == 5
    st = dict(con.execute("SELECT path, status FROM photos").fetchall())
    assert st["10-03-2026/IMG_0001.JPG"] == "queued"
    assert "10-03-2026/IMG_0002.JPG" not in st
    assert con.execute("SELECT count(*) FROM detections d JOIN photos p USING (photo_id) "
                       "WHERE p.path LIKE '%IMG_0003.JPG'").fetchone()[0] == 0


def test_add_unseen_marks_them_done_so_the_poller_skips_them(tmp_path):
    _, f = processed_backup(tmp_path, photos_of(n=4, cam_folder="ridge"),
                            extra=lambda con: (con.execute("INSERT INTO properties (name, created_at) VALUES "
                                                           "('North', '2026-01-01')"),
                                               con.execute("UPDATE cameras SET property_id = 2, name = 'Ridge cam' "
                                                           "WHERE camera = 'ridge'")))
    me = server(tmp_path, "me", photos_of(n=4))
    me.poll_once()
    staged = stage(me.settings, f)
    pv = merge.preview(me.settings, staged)
    assert pv["unseen"] == 4 and pv["cameras_to_add"] == []
    pv = merge.preview(me.settings, staged, add_unseen=True)
    assert pv["cameras_to_add"] == [{"id": "ridge", "name": "Ridge cam"}] and pv["properties_to_add"] == ["North"]
    res = merge.apply(me.settings, staged, add_unseen=True)
    assert res["merged"] == 8 and res["cameras_added"] == ["ridge"] and res["properties_added"] == ["North"]
    con = me.reader()
    assert con.execute("SELECT p.name FROM cameras c JOIN properties p USING (property_id) "
                       "WHERE camera = 'ridge'").fetchone()[0] == "North"
    me.source = photos_of(n=4, cam_folder="ridge")             # now the files show up here too
    assert pipeline.ingest(con, me.source, me.settings) == 0
    assert counts(con) == {"done": 8}


@pytest.mark.parametrize("theirs,mine,kind", [("", "Archive/", "add"), ("Archive/", "", "strip")])
def test_a_source_one_folder_up_still_matches(tmp_path, theirs, mine, kind):
    _, f = processed_backup(tmp_path, photos_of(prefix=theirs))
    me = server(tmp_path, "me", photos_of(prefix=mine))
    me.poll_once()
    staged = stage(me.settings, f)
    pv = merge.preview(me.settings, staged)
    assert pv["path_change"] == {"kind": kind, "folder": "Archive"} and pv["match"] == 6
    assert "Archive/" in merge.describe(pv)
    assert bring_in(me.settings, staged)["merged"] == 6
    con = me.reader()
    assert counts(con) == {"done": 6}
    assert con.execute("SELECT count(*) FROM sightings").fetchone()[0] == 6


def test_running_it_twice_changes_nothing(tmp_path):
    _, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"))
    me = server(tmp_path, "me", photos_of(cam_folder="ridge"))
    me.poll_once()
    staged = stage(me.settings, f)
    merge.apply(me.settings, staged, add_unseen=True)
    first = dump(me.settings.db_path)
    res = merge.apply(me.settings, staged, add_unseen=True)
    assert res["merged"] == 0 and res["already"] == 12
    assert dump(me.settings.db_path) == first


def test_the_file_is_checked_like_a_restore(tmp_path):
    me = server(tmp_path, "me", photos_of())
    s = me.settings
    with pytest.raises(backup.PasswordNeeded):
        merge.open_file(s, processed_backup(tmp_path, photos_of())[1], None, tmp_path / "x.db")
    with pytest.raises(backup.WrongPassword):
        merge.open_file(s, tmp_path / "b.tar.gz.enc", "not the password", tmp_path / "x.db")
    bad = tmp_path / "evil.tar.gz"
    with tarfile.open(bad, "w:gz") as t:
        data = b"x"
        i = tarfile.TarInfo("../etc/passwd")
        i.size = 1
        t.addfile(i, io.BytesIO(data))
    with pytest.raises(backup.BackupError):
        merge.open_file(s, bad, None, tmp_path / "x.db")
    assert not (tmp_path / "x.db").exists()


# --------------------------------------------------------------------------- older backups
def old_backup(tmp_path, version):
    """A backup from an older version: the other server's database taken back to schema `version`."""
    other, _ = processed_backup(tmp_path, photos_of(), password=None, embed=False)
    d = tmp_path / "old"
    d.mkdir()
    backup.snapshot_db(other.settings.db_path, d / "forecast.db")
    con = sqlite3.connect(d / "forecast.db")
    with con:
        con.execute("PRAGMA journal_mode = DELETE")
        if version < 5:
            con.execute("DROP TABLE imports")
            con.execute("DROP TABLE card_cameras")
        if version < 4:
            con.execute("DROP TABLE embeddings")
            con.execute("DROP TABLE user_labels")
        if version < 3:
            drop_columns(con, "detections", "alt_label", "alt_prob", "flag")
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(version),))
    con.close()
    out = tmp_path / f"old{version}.tar.gz"
    with tarfile.open(out, "w:gz") as t:
        t.add(d / "forecast.db", "forecast.db")
    return out


@pytest.mark.parametrize("version", [2, 3, 4])
def test_older_backups_are_migrated_on_a_copy_first(tmp_path, version):
    f = old_backup(tmp_path, version)
    original = f.read_bytes()
    me = server(tmp_path, "me", photos_of())
    me.poll_once()
    p = me.settings.data_dir / ".merge-old.db"
    assert merge.open_file(me.settings, f, None, p) == version
    assert f.read_bytes() == original
    c = sqlite3.connect(p)
    assert c.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0] == str(db.SCHEMA_VERSION)
    c.close()
    res = merge.apply(me.settings, p)
    assert res["merged"] == 6 and res["embeddings"] == 0
    assert counts(me.reader()) == {"done": 6}


# --------------------------------------------------------------------------- while the worker runs
class SlowDetector(FakeDetector):
    def __init__(self):
        self.started = threading.Event()

    def detect(self, im):
        self.started.set()
        time.sleep(0.02)
        return super().detect(im)


def test_merge_while_the_worker_is_processing(tmp_path):
    _, f = processed_backup(tmp_path, photos_of(n=40, cam_folder="ridge"), password=None)
    me = server(tmp_path, "me", photos_of(n=40, cam_folder="ridge"))
    det = me.detector = SlowDetector()
    me.poll_once()
    staged = stage(me.settings, f, None)
    worked = []
    th = threading.Thread(target=lambda: worked.append(me.work_once()))
    th.start()
    det.started.wait(5)
    res = bring_in(me.settings, staged)
    th.join(60)
    assert not th.is_alive()
    con = db.connect(me.settings.db_path)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert counts(con) == {"done": 80}
    # both got some photos: the worker the first ones, the merge the rest (and none was done by both)
    assert worked[0] >= 1 and res["merged"] >= 1
    assert res["merged"] + res["changed_meanwhile"] == res["match"]
    # every photo has its one box and one sighting: none twice, none lost
    assert con.execute("SELECT count(*) FROM detections").fetchone()[0] == 80
    assert tuple(con.execute("SELECT count(*), count(DISTINCT photo_id) FROM sightings").fetchone()) == (80, 80)
    assert con.execute("SELECT count(*) FROM sightings WHERE visit_id IS NULL").fetchone()[0] == 0
    con.close()


def test_the_worker_keeps_results_that_came_in_while_it_read(service, source):
    source.add("ridge/10-03-2026/a.jpg", T0)
    service.poll_once()
    con = service.reader()

    class Sneaky(FakeDetector):
        def detect(self, im):                                    # a merge commits while the photo is being read
            w = db.connect(service.settings.db_path)
            with w:
                w.execute("UPDATE photos SET status = 'done', ts = '2026-10-03T06:00:00'")
            w.close()
            return super().detect(im)
    assert pipeline.process_one(con, source, Sneaky(), FakeClassifier(), service.settings)
    r = con.execute("SELECT status, attempts, error FROM photos").fetchone()
    assert tuple(r) == ("done", 0, None)
    assert con.execute("SELECT count(*) FROM detections").fetchone()[0] == 0


# --------------------------------------------------------------------------- the CLI
def test_cli_dry_run_then_merge(tmp_path, monkeypatch, capsys):
    _, f = processed_backup(tmp_path, photos_of())
    me = server(tmp_path, "me", photos_of())
    me.poll_once()
    monkeypatch.setattr(cli.settings_store, "load_settings", lambda: me.settings)
    pwf = tmp_path / "pw"
    pwf.write_text(PW + "\n")
    before = dump(me.settings.db_path)
    cli.main(["merge-results", str(f), "--password-file", str(pwf), "--dry-run"])
    out = capsys.readouterr().out
    assert "6 photos match" in out and "Dry run: nothing was changed." in out
    assert dump(me.settings.db_path) == before
    cli.main(["merge-results", str(f), "--password-file", str(pwf)])
    out = capsys.readouterr().out
    assert "Brought in 6 photos" in out
    assert counts(me.reader()) == {"done": 6}
    assert not list(me.settings.data_dir.glob(".merge-*"))
    cli.main(["merge-results", str(f), "--password-file", str(pwf)])
    assert "Brought in 0 photos" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="wrong password"):
        bad = tmp_path / "bad"
        bad.write_text("nope nope nope\n")
        cli.main(["merge-results", str(f), "--password-file", str(bad)])


# --------------------------------------------------------------------------- the web app
@pytest.fixture
def me(tmp_path):
    sv = server(tmp_path, "me", photos_of(cam_folder="ridge"))
    sv.poll_once()
    return sv


@pytest.fixture
def client(me):
    return TestClient(create_app(me))


def check(client, path, password=PW, headers=None):
    h = {**A, "Content-Type": "application/octet-stream", **(headers or {})}
    if password is not None:
        h["X-Backup-Password"] = base64.b64encode(password.encode()).decode()
    return client.post("/web/api/admin/merge/check", headers=h, content=path.read_bytes())


def wait_done(client):
    for _ in range(500):
        j = client.get("/web/api/admin/merge", headers=A).json()
        if j["state"] in ("done", "failed"):
            return j
        time.sleep(0.02)
    raise AssertionError("the merge didn't finish")


def test_web_check_preview_apply(client, me, tmp_path):
    _, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"))
    before = dump(me.settings.db_path)
    r = check(client, f, password=None)
    assert r.status_code == 400 and r.json()["password"] == "needed"
    r = check(client, f, password="wrong password")
    assert r.status_code == 400 and r.json()["password"] == "wrong"
    r = check(client, f)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["preview"]["match"] == 12 and j["preview"]["schema"] == db.SCHEMA_VERSION and j["state"] == "idle"
    assert dump(me.settings.db_path) == before                  # checked, not changed
    assert client.post("/web/api/admin/merge/apply", headers=A, json={"id": "0" * 32}).status_code == 409
    r = client.post("/web/api/admin/merge/apply", headers=A, json={"id": j["id"]})
    assert r.status_code == 200
    j = wait_done(client)
    assert j["state"] == "done" and j["summary"]["merged"] == 12
    assert counts(me.reader()) == {"done": 12}
    assert me.recount_pending                                    # then the worker recounts and rebuilds the forecast
    assert not list(me.settings.data_dir.glob(".merge-*"))
    # the same id can't be used twice
    assert client.post("/web/api/admin/merge/apply", headers=A, json={"id": "a" * 32}).status_code == 409
    assert client.delete("/web/api/admin/merge", headers=A).json()["state"] == "idle"


def test_web_turns_down_bad_files_and_says_nothing_changed(client, me, tmp_path):
    (tmp_path / "junk.tar.gz").write_bytes(b"\x1f\x8bjunk")
    r = check(client, tmp_path / "junk.tar.gz", password=None)
    assert r.status_code == 400 and "damaged" in r.json()["detail"]
    r = client.post("/web/api/admin/merge/check", headers=A, content=b"")
    assert r.status_code == 400
    assert not list(me.settings.data_dir.glob(".merge-*"))


def test_web_auth_matrix(client, me, tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    share = {"Authorization": "Bearer " + k["token"]}
    for h, code in (({}, 401), ({"X-API-Token": "wrong"}, 401), (share, 403)):
        assert client.post("/web/api/admin/merge/check", headers=h, content=f.read_bytes()).status_code == code
        assert client.post("/web/api/admin/merge/apply", headers=h, json={"id": "a" * 32}).status_code == code
        assert client.get("/web/api/admin/merge", headers=h).status_code == code
        assert client.delete("/web/api/admin/merge", headers=h).status_code == code
    assert not list(me.settings.data_dir.glob(".merge-*"))
    assert counts(me.reader()) == {"queued": 12}


def test_web_never_echoes_the_password(client, me, tmp_path, caplog):
    _, f = processed_backup(tmp_path, photos_of())
    texts = [check(client, f, password=p).text for p in ("wrong one here", PW)]
    j = client.post("/web/api/admin/merge/apply", headers=A, json={"id": client.get(
        "/web/api/admin/merge", headers=A).json()["id"]})
    texts.append(j.text)
    texts.append(json.dumps(wait_done(client)))
    r = client.post("/web/api/admin/merge/apply", headers=A, json={"id": PW})     # a malformed id isn't echoed
    assert r.status_code == 400
    texts.append(r.text)
    everything = caplog.text + "\n".join(texts)
    for secret in (PW, "wrong one here", "other-server-token", OTHER_SECRET, "made-up-private-key"):
        assert secret not in everything, secret


def test_web_merge_reports_into_the_job_list(client, me, tmp_path, monkeypatch):
    """Bringing in results shows as its own line in the page banner's job list while it runs."""
    _, f = processed_backup(tmp_path, photos_of())
    j = check(client, f).json()
    seen = []
    real = merge.apply

    def spy(s, staged, add_unseen=False, progress=None):
        def prog(done, total):
            progress(done, total)
            seen.append([(x["kind"], x["label"], x["done"], x["total"]) for x in me.jobs.list()])
        return real(s, staged, add_unseen=add_unseen, progress=prog)
    monkeypatch.setattr(merge, "apply", spy)
    assert client.post("/web/api/admin/merge/apply", headers=A, json={"id": j["id"]}).status_code == 200
    assert wait_done(client)["state"] == "done"
    assert seen[0] == [("merge", "Bringing in results", 0, 6)] and seen[-1] == [("merge", "Bringing in results", 6, 6)]
    assert me.jobs.list() == []
