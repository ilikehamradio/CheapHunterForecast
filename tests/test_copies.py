"""Deleting exact copies of photos (copies.py): only a file whose every byte is in another file of the same storage,
the counted photo, goes. The dangerous cases: one file under two names (hard link, linked folder, letter case, a
storage that hides it), two storages on one folder, files that change or vanish meanwhile, a crash in between.
Made-up photos in temporary folders, and a real rclone writing into one."""
import json
import os
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from chforecast import copies, db, storage, tidy, uploads
from chforecast.config import Settings
from tests.conftest import jpeg
from tests.test_tidy import ACK, ADMIN, HAS_RCLONE, T0, lib_settings, make, put, q

COUNTS = ("SELECT count(*) FROM visits", "SELECT count(*), sum(count) FROM sightings", "SELECT count(*) FROM detections",
          "SELECT count(*) FROM photos WHERE status = 'done'", "SELECT count(*) FROM corrections")


def read_all(svc):
    svc.poll_once()
    svc.work_once()


def fill(root: Path, n=3):
    for i in range(1, n + 1):
        data = put(root, f"creek/IMG_{i:04d}.JPG", i)
        (root / f"creek/IMG_{i:04d} (1).JPG").write_bytes(data)
    put(root, "creek/IMG_0100.JPG", 40)


@pytest.fixture
def lib(tmp_path):
    s = lib_settings(tmp_path)
    root = storage.library_dir(s)
    fill(root)
    svc, client = make(s)
    read_all(svc)
    return svc, client, root


def listing(client, cam="creek"):
    r = client.get("/web/api/admin/copies", params={"camera": cam}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def delete(client, ids, warning=ACK):
    return client.post("/web/api/admin/copies/delete", headers=ADMIN, json={"ids": ids, "warning": warning})


def pair(svc):
    """(id, path, kept path) of one copy."""
    pid = q(svc, "SELECT min(photo_id) FROM photos WHERE status = 'duplicate'")[0][0]
    return pid, q(svc, "SELECT path FROM photos WHERE photo_id = ?", pid)[0][0], svc.copies._kept(svc.reader(), pid, 1)["path"]


def cam(client, name="creek"):
    return next(c for c in client.get("/api/v1/status", headers=ADMIN).json()["cameras"] if c["camera"] == name)


def files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and "creek" in p.parts)


def test_exact_copies_go_and_nothing_else_changes(lib):
    svc, client, root = lib
    before = [q(svc, x) for x in COUNTS]
    c = cam(client)
    assert (c["photos"], c["copies"], c["copies_deletable"]) == (4, 3, True)
    o = listing(client)
    assert o["total"] == len(o["items"]) == 3 and not o["stays"] and not o["read_only"] and o["warning"]
    ids = [x["id"] for x in o["items"]]
    assert delete(client, ids, None).json()["needs_ack"]                    # the write warning first
    assert len(files(root)) == 7
    r = delete(client, ids).json()
    assert r == {"deleted": ids, "skipped": [], "problem": None}
    left = files(root)
    assert left == sorted([x["kept"]["path"] for x in o["items"]] + ["creek/IMG_0100.JPG"])
    assert [q(svc, x) for x in COUNTS] == before
    c = cam(client)
    assert (c["photos"], c["copies"], c["copies_deletable"]) == (4, 0, False)
    assert delete(client, ids).json()["deleted"] == ids                     # pressed twice: nothing left to do
    read_all(svc)
    assert q(svc, "SELECT count(*) FROM photos") == [(4,)] and [q(svc, x) for x in COUNTS] == before
    assert not list(svc.tidy.tmp_dir().iterdir())


def test_uploads_and_deletes_go_on_with_the_acceptance_from_before(lib):
    """An owner who accepted the write warning on an older server (version 2) isn't asked again."""
    svc, client, root = lib
    with svc.writer() as w:
        w.execute("INSERT INTO write_acks (target, version, accepted_at) VALUES (?, 2, '2026-12-01T00:00:00Z')",
                  (svc.uploads.target().key,))
    data = jpeg(T0 + timedelta(days=9), color=(9, 99, 199))
    r = client.post("/api/v1/admin/uploads", headers=ADMIN, json={"camera": "creek", "files": 1, "bytes": len(data)})
    assert r.status_code == 201, r.text
    r = client.put(f"/api/v1/admin/uploads/{r.json()['id']}/files?name=NEW.JPG", headers=ADMIN, content=data)
    assert r.json()["result"] == "added", r.text
    o = listing(client)
    assert o["warning"] is None and delete(client, [o["items"][0]["id"]], None).json()["deleted"]


def test_only_the_owner(lib):
    svc, client, _ = lib
    assert client.get("/web/api/admin/copies?camera=creek").status_code == 401
    k = client.post("/api/v1/share-keys", headers=ADMIN, json={"label": "a friend", "scopes": ["forecast"]}).json()
    tok = next(v for x, v in k.items() if x in ("token", "key") and v)
    for r in (client.get("/web/api/admin/copies?camera=creek", headers={"X-API-Token": tok}),
              client.post("/web/api/admin/copies/delete", headers={"X-API-Token": tok}, json={"ids": [1]})):
        assert r.status_code == 403


def test_a_folder_the_server_only_reads(tmp_path):
    root = tmp_path / "photos"
    fill(root, 2)
    svc, client = make(Settings(data_dir=tmp_path / "data", source=f"local:{root}", tz="America/Denver",
                                weather_enabled=False, api_token="test-token"))
    read_all(svc)
    o = listing(client)
    assert not o["items"] and len(o["read_only"][0]["files"]) == 2 and not cam(client)["copies_deletable"]
    pid = pair(svc)[0]
    r = delete(client, [pid]).json()
    assert not r["deleted"] and "can't delete" in r["skipped"][0]["reason"] and len(files(root)) == 5


def test_same_time_and_size_but_other_bytes_is_never_offered(lib):
    svc, client, root = lib
    data = jpeg(T0 + timedelta(minutes=13 * 40), color=((40 * 37) % 255, (40 * 91) % 255, 60))
    alike = bytearray(data)
    alike[-3] ^= 1                                                           # one bit
    (root / "creek/IMG_0200.JPG").write_bytes(bytes(alike))
    read_all(svc)
    pid = q(svc, "SELECT photo_id FROM photos WHERE path = 'creek/IMG_0200.JPG' AND status = 'duplicate'")[0][0]
    o = listing(client)
    assert o["total"] == 4 and pid not in [x["id"] for x in o["items"]]
    assert [x["reason"] for x in o["stays"]] == [copies.LOOKS_ALIKE]
    assert delete(client, [pid]).json()["skipped"] and (root / "creek/IMG_0200.JPG").read_bytes() == bytes(alike)


@pytest.mark.parametrize("how", ["hard link", "linked file", "linked folder"])
def test_one_file_under_two_names(lib, how):
    svc, client, root = lib
    pid, path, keep = pair(svc)
    p, k = root / path, root / keep
    p.unlink()
    if how == "hard link":
        os.link(k, p)
    elif how == "linked file":
        p.symlink_to(k)
    else:                                                                    # creek/ is a link to another folder
        p.write_bytes(k.read_bytes())
        (root / "creek").rename(root / "_real")
        (root / "creek").symlink_to(root / "_real")
    r = delete(client, [pid]).json()
    assert not r["deleted"] and len(r["skipped"]) == 1, r
    assert p.exists() and k.exists() and db.get_meta(svc.reader(), copies.ASIDE) is None


class Aliased(copies.LocalStore):
    """A storage where both names reach one file and nothing says so (letter case, or a link on the NAS)."""
    names: tuple = ()

    def _p(self, rel):
        return super()._p(self.names[0] if rel in self.names else rel)


def test_a_storage_that_hides_that_two_names_are_one_file(lib, monkeypatch):
    svc, client, root = lib
    pid, path, keep = pair(svc)
    (root / path).unlink()                                                   # one real file, both names reach it
    st = Aliased(root)
    st.names = (keep, path)
    monkeypatch.setattr(svc.copies, "_two_files", lambda *a: None)          # as on a NAS: no inode to look at
    with pytest.raises(copies.Skip, match="one and the same"):
        svc.copies.delete_one(st, 1, pid)
    assert (root / keep).is_file() and not list(root.rglob("*.chf-copy"))
    assert db.get_meta(svc.reader(), copies.ASIDE) is None


def test_two_storages_on_the_same_folder_never_lose_the_file(lib):
    svc, client, root = lib
    con = svc.reader()
    pid, path, keep = pair(svc)
    # the second storage's rows of the same folder: every one a "copy" of the first one's
    with svc.writer() as w:
        w.execute("INSERT INTO sources (source_id, spec, enabled, is_default, added_at) VALUES (2, ?, 1, 0, '')",
                  (f"local:{root}/",))
        w.execute("INSERT INTO photos (photo_id, source_id, path, size, status, camera, queued_at) SELECT 900, 2, path, "
                  "size, 'duplicate', camera, '' FROM photos WHERE path = ?", (keep,))
        w.execute("INSERT INTO photo_hashes SELECT 900, size, sha256 FROM photo_hashes WHERE photo_id = ?",
                  (svc.copies._kept(con, pid, 1)["photo_id"],))
    svc.storages.srcs[2] = svc.storages.srcs[1]
    o = listing(client)
    assert 900 not in [x["id"] for x in o["items"]] and [x["reason"] for x in o["stays"]] == [copies.ELSEWHERE]
    r = delete(client, [900]).json()
    assert not r["deleted"] and r["skipped"] and (root / keep).is_file()


def test_the_counted_photo_is_gone_or_changed(lib):
    svc, client, root = lib
    pid, path, keep = pair(svc)
    data = (root / keep).read_bytes()
    (root / keep).unlink()
    assert "isn't in the storage" in delete(client, [pid]).json()["skipped"][0]["reason"]
    (root / keep).write_bytes(data[:-1] + b"x")
    assert "changed" in delete(client, [pid]).json()["skipped"][0]["reason"]
    assert (root / path).read_bytes() == data


def test_the_copy_changed_or_was_deleted_by_hand(lib):
    svc, client, root = lib
    pid, path, keep = pair(svc)
    data = (root / path).read_bytes()
    (root / path).write_bytes(data[:-1] + b"x")
    assert "aren't the same" in delete(client, [pid]).json()["skipped"][0]["reason"]
    (root / path).unlink()
    assert delete(client, [pid]).json()["deleted"] == [pid] and (root / keep).read_bytes() == data


@pytest.mark.parametrize("which", ["copy", "kept", "kept gone"])
def test_a_file_that_changes_between_the_check_and_the_delete(lib, monkeypatch, which):
    """Same size, same time stamp: nothing but its bytes says so."""
    svc, client, root = lib
    pid, path, keep = pair(svc)
    real = copies.LocalStore.move

    def move(self, rel, to):
        real(self, rel, to)
        if to.endswith(".chf-copy"):
            f = self._p(to if which == "copy" else keep)
            if which == "kept gone":
                f.unlink()
                return
            st = f.stat()
            f.write_bytes(f.read_bytes()[:-1] + b"x")
            os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    monkeypatch.setattr(copies.LocalStore, "move", move)
    r = delete(client, [pid]).json()
    assert not r["deleted"] and (root / path).is_file() and not list(root.rglob("*.chf-copy"))
    assert q(svc, "SELECT status FROM photos WHERE photo_id = ?", pid) == [("duplicate",)]


class Killed(BaseException):
    pass


@pytest.mark.parametrize("when", ["renamed", "deleted"])
def test_a_crash_halfway(lib, monkeypatch, when):
    svc, client, root = lib
    before = [q(svc, x) for x in COUNTS]
    pid, path, keep = pair(svc)
    real = copies.LocalStore.delete

    def die(self, rel):
        if when == "deleted":
            real(self, rel)
        raise Killed()
    with monkeypatch.context() as m:
        m.setattr(copies.LocalStore, "delete", die)
        m.setattr(copies.Copies, "_put_back", lambda *a, **k: None)         # a power cut puts nothing back
        with pytest.raises(Killed):
            svc.copies.delete_one(copies.LocalStore(root), 1, pid)
    assert not (root / path).exists() and (root / keep).is_file()
    svc2, client2 = make(svc.settings)                                       # the server starts again
    svc2.copies.recover()
    assert db.get_meta(svc2.reader(), copies.ASIDE) is None and not list(root.rglob("*.chf-copy"))
    assert (root / path).is_file() == (when == "renamed")
    assert cam(client2)["copies"] == (3 if when == "renamed" else 2)
    assert [q(svc2, x) for x in COUNTS] == before


def test_a_storage_that_may_not_delete(lib, monkeypatch):
    svc, client, root = lib

    def no(self, rel):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(copies.LocalStore, "delete", no)
    ids = [x["id"] for x in listing(client)["items"]]
    r = delete(client, ids).json()
    assert r["problem"] == copies.NO_DELETE and not r["deleted"] and len(files(root)) == 7


@pytest.mark.skipif(not HAS_RCLONE, reason="needs rclone")
def test_on_connected_storage_with_rclone(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "TEST_TYPES", {"local"})
    folder = tmp_path / "nas"
    fill(folder, 2)
    s = Settings(data_dir=tmp_path / "data", source=f"rclone:nas:{folder}", tz="America/Denver", weather_enabled=False,
                 api_token="test-token")
    d = Path(s.data_dir) / "rclone"
    d.mkdir(parents=True)
    (d / "rclone.conf").write_text("[nas]\ntype = local\ncopy_links = true\n")
    s.source = f"local:{folder}"                                             # read directly, written through rclone
    svc, client = make(s)
    read_all(svc)
    svc.settings.source = f"rclone:nas:{folder}"
    monkeypatch.setattr(svc.tidy, "write_target", lambda sid: (
        uploads.Target("remote", "k", "your NAS"), tidy.RcloneStore(f"nas:{folder}", svc.uploads._run, svc.tidy.tmp_dir())))
    pid, path, keep = pair(svc)
    data = (folder / path).read_bytes()
    (folder / keep).unlink()                                                 # the NAS made one name a link to the other
    (folder / keep).symlink_to(folder / path)
    r = delete(client, [pid]).json()
    assert not r["deleted"] and "one and the same" in r["skipped"][0]["reason"], r
    assert (folder / path).read_bytes() == data
    (folder / keep).unlink()
    (folder / keep).write_bytes(data)
    r = delete(client, [pid]).json()
    assert r["deleted"] == [pid], r
    assert not (folder / path).exists() and (folder / keep).read_bytes() == data
    assert not list(folder.rglob("*.chf-copy"))


def test_the_page_says_what_goes_and_what_stays():
    if not shutil.which("node"):
        pytest.skip("no node")
    js = Path(copies.__file__).parent / "webapp" / "copies.js"
    o = {"total": 3, "more": 0, "warning": None, "read_only": [{"message": copies.READ_ONLY, "files": ["a/<b>.JPG"]}],
         "stays": [{"path": "a/x.JPG", "name": "x.JPG", "reason": copies.LOOKS_ALIKE}],
         "items": [{"id": 2, "path": "a/1 (1).JPG", "name": "1 (1).JPG", "size": 9, "ts": "2026-11-03T06:00:00",
                    "kept": {"id": 1, "path": "a/1.JPG", "name": "1.JPG"}}]}
    code = (f"global.window = {{}}; require({json.dumps(str(js))}); const c = window.chfCopies, o = {json.dumps(o)};"
            "console.log(JSON.stringify([c.html(o, 'Creek'), c.html({...o, items: []}, 'Creek'), c.askHtml(5)]))")
    full, none, ask = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert "Delete <b>1 (1).JPG</b>" in full and "Keep <b>1.JPG</b>" in full and "Delete 1 copy…" in full
    assert "a/&lt;b&gt;.JPG" in full and copies.LOOKS_ALIKE.split(",")[0] in full and "cpgo" not in none
    assert "Delete 5 copies from your photo storage?" in ask and "The other copy of each photo stays" in ask and "no undo" in ask
    assert "btn danger cpgo" in full and "btn danger cpyes" in ask
