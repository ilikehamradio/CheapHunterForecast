"""Delete copies (copies.py): a copy renamed for its check always gets its own name back, whatever the storage does:
a connection that drops right after the rename, a drive that isn't mounted at the restart."""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from chforecast import copies, tidy, uploads
from chforecast.config import Settings
from tests.test_copies import Killed, delete, fill, lib, listing, pair, read_all  # noqa: F401  (lib: a fixture)
from tests.test_tidy import HAS_RCLONE, make, q

L = copies.LocalStore


def state(root):
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()[:10]
    return out


def servable(root):
    return {h for n, h in state(root).items() if n.lower().endswith(".jpg")}


def check(root, before, what=""):
    now = state(root)
    print(what, json.dumps(now, indent=1))
    assert servable(root) == set(before.values()), "content no longer reachable as a photo"
    assert not [n for n in now if n.endswith(".chf-copy")], "stranded"


def nas(tmp_path, monkeypatch, prep, conf="[nas]\ntype = local\ncopy_links = true\n"):
    folder = tmp_path / "nas"; prep(folder)
    s = Settings(data_dir=tmp_path / "data", source=f"local:{folder}", tz="America/Denver", weather_enabled=False, api_token="test-token")
    d = Path(s.data_dir) / "rclone"; d.mkdir(parents=True)
    (d / "rclone.conf").write_text(conf)
    svc, client = make(s); read_all(svc)
    st = tidy.RcloneStore(f"nas:{folder}", svc.uploads._run, svc.tidy.tmp_dir())
    monkeypatch.setattr(svc.tidy, "write_target", lambda sid: (uploads.Target("remote", "k", "your NAS"), st))
    return svc, client, folder, st


@pytest.mark.skipif(not HAS_RCLONE, reason="needs rclone")
def test_linked_folder_on_the_nas_and_a_dropped_connection(tmp_path, monkeypatch):
    """a linked folder on the NAS shows one file twice; the connection drops for a moment right after the rename; the
    next copy of the same request then overwrites the record of the renamed file: the ONLY file of the photo is left
    as *.chf-copy, and the counted photo disappears with the next sync."""
    def prep(r): fill(r, 2); (r / "alias").symlink_to("creek")
    svc, client, folder, st = nas(tmp_path, monkeypatch, prep)
    pid, path, keep = pair(svc)
    (folder / path).unlink()
    with svc.writer() as w: w.execute("UPDATE photos SET path=? WHERE photo_id=?", ("alias/" + Path(keep).name, pid))
    before = state(folder); run = svc.uploads._run; n = {"off": 0, "seen": 0}
    done0 = q(svc, "SELECT count(*) FROM photos WHERE status='done'")
    def flaky(*a, **k):
        if n["off"]:
            n["off"] -= 1; raise uploads.WriteError("dial tcp: connection refused")
        out = run(*a, **k)
        if a[0] == "moveto" and not n["seen"]: n.update(seen=1, off=2)
        return out
    st.run = flaky
    ids = [r[0] for r in q(svc, "SELECT photo_id FROM photos WHERE status='duplicate' ORDER BY photo_id")]
    print(ids, delete(client, ids).json())
    svc.copies.recover(); listing(client); read_all(svc); read_all(svc)
    print(done0, q(svc, "SELECT count(*) FROM photos WHERE status='done'"))
    check(folder, before)


@pytest.mark.skipif(not HAS_RCLONE, reason="needs rclone")
def test_put_back_offline_rclone_then_batch(tmp_path, monkeypatch):
    svc, client, folder, st = nas(tmp_path, monkeypatch, lambda r: fill(r, 3))
    before = state(folder); run = svc.uploads._run
    n = {"off": 0, "seen": 0}
    def flaky(*a, **k):
        if a[0] == "moveto" and not n["seen"]:
            n["seen"] = 1; out = run(*a, **k); n["off"] = 3; return out       # link down for the next 3 calls
        if n["off"]:
            n["off"] -= 1; raise uploads.WriteError("dial tcp: connection refused")
        return run(*a, **k)
    st.run = flaky
    print(delete(client, [x["id"] for x in listing(client)["items"]]).json())
    svc.copies.recover(); listing(client); read_all(svc); check(folder, before)


def test_storage_hiccup_then_next_copy(lib, monkeypatch):
    """The storage drops out right after the first rename (delete and put-back fail), then is back for the next copy."""
    svc, client, root = lib
    before = state(root)
    ids = [x["id"] for x in listing(client)["items"]]
    rm, rd = L.move, L.delete
    bad = [True]
    def move(self, rel, to):
        if rel.endswith(".chf-copy") and bad[0]:
            bad[0] = False
            raise OSError(5, "Input/output error")
        rm(self, rel, to)
    n = [0]
    def dele(self, rel):
        n[0] += 1
        if n[0] == 1: raise OSError(5, "Input/output error")
        rd(self, rel)
    monkeypatch.setattr(L, "move", move); monkeypatch.setattr(L, "delete", dele)
    print(delete(client, ids).json())
    svc.copies.recover(); listing(client); read_all(svc)
    check(root, before)


@pytest.mark.parametrize("empty_mount_point", [False, True])
def test_restart_while_drive_not_mounted(lib, monkeypatch, empty_mount_point):
    svc, client, root = lib
    before = state(root)
    pid, path, keep = pair(svc)
    def die(self, rel): raise Killed()
    with monkeypatch.context() as m:
        m.setattr(L, "delete", die); m.setattr(copies.Copies, "_put_back", lambda *a, **k: None)
        with pytest.raises(Killed): svc.copies.delete_one(L(root), 1, pid)
    away = root.with_name("away"); root.rename(away)
    if empty_mount_point: root.mkdir()
    svc2, c2 = make(svc.settings)
    svc2.copies.recover()
    assert len(svc2.copies.pending(svc2.reader())) == 1          # kept until the drive is there
    if root.exists(): shutil.rmtree(root)
    away.rename(root)
    svc2.copies.recover(); listing(c2); read_all(svc2)
    check(root, before)


def test_the_job_stops_and_names_the_file_that_waits(lib, monkeypatch):
    svc, client, root = lib
    before = state(root)
    ids = [x["id"] for x in listing(client)["items"]]
    rm = L.move

    def gone(*a):
        raise OSError(5, "Input/output error")

    def move(self, rel, to):
        rm(self, rel, to)
        monkeypatch.setattr(L, "stat", gone)
        monkeypatch.setattr(L, "fetch", gone)
    stat, fetch = L.stat, L.fetch
    monkeypatch.setattr(L, "move", move)
    r = delete(client, ids).json()
    path = svc.copies.pending(svc.reader())[0][1]["path"]
    assert not r["deleted"] and not r["skipped"] and path in r["problem"] and ".chf-copy" in r["problem"]
    assert sum(n.endswith(".chf-copy") for n in state(root)) == 1                  # no other was touched
    r = delete(client, ids).json()                                                 # still away: refused, record kept
    assert path in r["problem"] and len(svc.copies.pending(svc.reader())) == 1
    assert path in listing(client)["waiting"][0]
    monkeypatch.setattr(L, "stat", stat)
    monkeypatch.setattr(L, "fetch", fetch)
    monkeypatch.setattr(L, "move", rm)
    svc.poll_once()                                                                # the next look at the storage
    check(root, before)
    assert not svc.copies.pending(svc.reader()) and delete(client, ids).json()["deleted"] == ids


def test_a_delete_whose_answer_got_lost_counts_as_done(lib, monkeypatch):
    svc, client, root = lib
    rd = L.delete

    def dele(self, rel):
        rd(self, rel)
        raise OSError(110, "Connection timed out")
    monkeypatch.setattr(L, "delete", dele)
    ids = [x["id"] for x in listing(client)["items"]]
    r = delete(client, ids).json()
    assert r == {"deleted": ids, "skipped": [], "problem": None} and not svc.copies.pending(svc.reader())


def test_another_file_took_the_name_meanwhile(lib, monkeypatch):
    svc, client, root = lib
    pid, path, keep = pair(svc)
    data = (root / path).read_bytes()

    def die(self, rel):
        (root / path).write_bytes(b"another file")
        raise Killed()
    with monkeypatch.context() as m:
        m.setattr(L, "delete", die)
        with pytest.raises(Killed):
            svc.copies.delete_one(L(root), 1, pid)
    p = Path(path)
    assert (root / path).read_bytes() == b"another file" and (root / p.with_name(p.stem + "~2" + p.suffix)).read_bytes() == data
    assert not svc.copies.pending(svc.reader())
