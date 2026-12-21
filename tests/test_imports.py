"""The import engine (imports.py): hash-skip, verification, cancel, failures, and that a card is never changed."""
import hashlib
import os
import threading
from pathlib import Path

import pytest

from chforecast import imports
from chforecast.imports import Hub, Import, Tracker


def make_card(root: Path, n=5, size=3000, extra=True) -> Path:
    files = root / "files"
    for i in range(n):
        p = files / "DCIM" / "100MEDIA" / f"IMAG{i:04d}.JPG"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(bytes([i]) * size + os.urandom(16))
    if extra:
        (files / "DCIM" / "100MEDIA" / "CLIP0001.MP4").write_bytes(os.urandom(5000))
        (files / "System Volume Information").mkdir()
        (files / "System Volume Information" / "IndexerVolumeGuid.jpg").write_bytes(b"x")
        (files / ".Trashes").mkdir()
        (files / ".Trashes" / "old.jpg").write_bytes(b"x")
        (files / "notes.txt").write_text("not a photo")
    return files


def snapshot(root: Path) -> dict:
    """Every file and folder under root with its content hash, size, mode and times: proof nothing changed."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            st = p.lstat()
            out[str(p.relative_to(root))] = (st.st_mode, st.st_size, st.st_mtime_ns,
                                             hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
    return out


class Recorder:
    def __init__(self):
        self.events = []

    def __call__(self, imp, changed):
        self.events.append((imp.state, imp.files_done, imp.files_skipped, imp.bytes_done))


def run(card, library, camera="north", cancel=None, imp=None):
    imp = imp or Import(id=imports.new_id(), source="sd", card_label="CAM")
    rec = Recorder()
    tr = Tracker(imp, rec)
    imports.copy_tree(card, library, camera, tr, cancel or threading.Event(), day="2026-10-03")
    tr.state("done")
    return imp, rec


def test_copies_photos_and_videos_and_verifies(tmp_path):
    card = make_card(tmp_path / "card")
    lib = tmp_path / "lib"
    imp, rec = run(card, lib)
    got = sorted(p.relative_to(lib).as_posix() for p in lib.rglob("*") if p.is_file() and not p.name.startswith("."))
    assert got == sorted([f"north/2026-10-03/DCIM/100MEDIA/IMAG{i:04d}.JPG" for i in range(5)]
                         + ["north/2026-10-03/DCIM/100MEDIA/CLIP0001.MP4"])    # no .txt, no hidden or system folders
    for p in lib.rglob("*.JPG"):
        assert p.read_bytes() == (card / p.relative_to(lib / "north/2026-10-03")).read_bytes()
    assert (imp.files_total, imp.files_done, imp.files_skipped) == (6, 6, 0)
    assert imp.bytes_done == imp.bytes_total
    assert [e[0] for e in rec.events][0] == "copying" and rec.events[-1][0] == "done"
    assert "verifying" in [e[0] for e in rec.events]
    assert not list(lib.rglob("*.chf-part"))
    assert imports.Index(lib).count() == 6


def test_second_import_skips_by_content(tmp_path):
    card = make_card(tmp_path / "card")
    lib = tmp_path / "lib"
    run(card, lib)
    # the camera reuses names after a format: new content under old names is new; old content anywhere is skipped
    (card / "DCIM/100MEDIA/IMAG0000.JPG").write_bytes(b"new photo, same name" * 100)
    (card / "DCIM/100MEDIA/COPY.JPG").write_bytes((card / "DCIM/100MEDIA/IMAG0001.JPG").read_bytes())
    imp, _ = run(card, lib)
    assert (imp.files_total, imp.files_done, imp.files_skipped) == (7, 1, 6)
    # the new IMAG0000.JPG got a free name, the first one is untouched
    names = sorted(p.name for p in (lib / "north/2026-10-03/DCIM/100MEDIA").iterdir())
    assert "IMAG0000~2.JPG" in names and "COPY.JPG" not in names


def test_card_is_never_changed(tmp_path, monkeypatch):
    card = make_card(tmp_path / "card")
    before = snapshot(card)
    touched = []
    real = {n: getattr(os, n) for n in ("remove", "unlink", "rename", "replace", "rmdir", "chmod", "utime")}

    def guard(name):
        def f(p, *a, **k):
            for x in (p, *a[:1]):
                if isinstance(x, (str, bytes, os.PathLike)) and str(Path(os.fsdecode(x)).resolve()).startswith(
                        str(card.resolve())):
                    touched.append((name, x))
            return real[name](p, *a, **k)
        return f
    for n in real:
        monkeypatch.setattr(os, n, guard(n))
    real_open = open

    def guarded_open(p, mode="r", *a, **k):
        if any(c in mode for c in "wax+") and str(Path(p).resolve()).startswith(str(card.resolve())):
            touched.append(("open", p, mode))
        return real_open(p, mode, *a, **k)
    monkeypatch.setattr("builtins.open", guarded_open)
    run(card, tmp_path / "lib")
    run(card, tmp_path / "lib")                         # and when everything is skipped
    assert touched == []
    assert snapshot(card) == before


def test_works_on_a_read_only_card(tmp_path):
    card = make_card(tmp_path / "card", extra=False)
    for dirpath, dirnames, filenames in os.walk(card):
        for n in filenames:
            os.chmod(Path(dirpath) / n, 0o444)
        os.chmod(dirpath, 0o555)
    try:
        imp, _ = run(card, tmp_path / "lib")
        assert imp.files_done == 5
    finally:
        for dirpath, dirnames, filenames in os.walk(card):
            os.chmod(dirpath, 0o755)


def test_cancel_keeps_verified_files(tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "EMIT_EVERY", 0)
    card = make_card(tmp_path / "card", n=6, extra=False)
    lib = tmp_path / "lib"
    cancel = threading.Event()
    imp = Import(id="imp_x", source="sd")
    done = []

    def report(i, changed):
        if i.files_done >= 2 and not cancel.is_set():
            cancel.set()
        done.append(i.state)
    tr = Tracker(imp, report)
    with pytest.raises(imports.Cancelled):
        imports.copy_tree(card, lib, "north", tr, cancel, day="d")
    kept = [p for p in lib.rglob("*.JPG")]
    assert 2 <= len(kept) < 6
    for p in kept:                                     # what's kept is whole and right
        assert p.read_bytes() == (card / p.relative_to(lib / "north/d")).read_bytes()
    assert not list(lib.rglob("*.chf-part"))
    assert imports.Index(lib).count() == len(kept)


def test_failure_mid_copy_keeps_what_was_verified(tmp_path, monkeypatch):
    card = make_card(tmp_path / "card", n=4, extra=False)
    lib = tmp_path / "lib"
    real_open, calls = open, []

    def flaky(p, mode="r", *a, **k):
        if "r" in mode and "b" in mode and str(p).startswith(str(card)):
            calls.append(p)
            if len(calls) == 3:
                raise OSError(5, "Input/output error")
        return real_open(p, mode, *a, **k)
    monkeypatch.setattr("builtins.open", flaky)
    imp = Import(id="imp_y", source="sd")
    with pytest.raises(OSError) as e:
        imports.copy_tree(card, lib, "north", Tracker(imp, lambda *a: None), threading.Event(), day="d")
    assert len(list(lib.rglob("*.JPG"))) == 2 and imp.files_done == 2
    assert not list(lib.rglob("*.chf-part"))
    msg = imports.plain_os_error(e.value)
    assert "stopped answering" in msg and "/" not in msg


def test_a_bad_copy_is_caught_and_removed(tmp_path, monkeypatch):
    card = make_card(tmp_path / "card", n=1, extra=False)
    lib = tmp_path / "lib"
    monkeypatch.setattr(imports, "_hash_file", lambda p, cancel=None: "0" * 64)   # the drive "returns" other bytes
    with pytest.raises(imports.ImportError_) as e:
        imports.copy_tree(card, lib, "north", Tracker(Import(id="i", source="sd"), lambda *a: None),
                          threading.Event(), day="d")
    assert "didn't match" in str(e.value)
    assert not [p for p in lib.rglob("*") if p.is_file() and p.name != imports.INDEX_NAME]
    assert imports.Index(lib).count() == 0


def test_big_files_stream(tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "IN_MEMORY", 1000)
    card = make_card(tmp_path / "card", n=2, size=5000, extra=False)
    lib = tmp_path / "lib"
    imp, _ = run(card, lib)
    assert imp.files_done == 2
    imp, _ = run(card, lib)
    assert imp.files_skipped == 2 and not list(lib.rglob("*.chf-part"))


def test_full_drive_stops_plainly(tmp_path, monkeypatch):
    card = make_card(tmp_path / "card", n=1, extra=False)
    monkeypatch.setattr(imports, "free_bytes", lambda p: 10)
    with pytest.raises(imports.ImportError_) as e:
        run(card, tmp_path / "lib")
    assert "full" in str(e.value)


def test_camera_names():
    assert imports.clean_camera("  North  feeder ") == "North feeder"
    for bad in ("../etc", "/abs", ".hidden", "_x", "a/b", "", "x" * 65):
        with pytest.raises(ValueError):
            imports.clean_camera(bad)


# --------------------------------------------------------------------------- the hub
@pytest.fixture
def hub(service):
    return service.hub


def test_hub_stores_finished_imports_and_lists_recent(hub):
    for i in range(25):
        imp = Import(id=f"imp_{i:02d}", source="sftp", state="copying", started_at=f"2026-10-03T10:{i:02d}:00+00:00")
        hub.update(imp)
        imp.state = "done"
        hub.update(imp)
    out = hub.listing()
    assert out["active"] is None and len(out["recent"]) == 20
    assert out["recent"][0]["id"] == "imp_24"
    assert list(out["recent"][0]) == list(Import.API_FIELDS)


def test_hub_active_and_rate(hub, monkeypatch):
    t = [100.0]
    monkeypatch.setattr(imports.time, "monotonic", lambda: t[0])
    imp = Import(id="imp_a", source="sd", state="copying", bytes_total=10_000_000)
    hub.update(imp)
    t[0] += 2
    imp.bytes_done = 4_000_000
    hub.update(imp)
    a = hub.listing()["active"]
    assert a["id"] == "imp_a" and a["rate_bps"] == 2_000_000 and a["eta_s"] == 3


def test_hub_throttles_progress(hub, monkeypatch):
    t = [100.0]
    monkeypatch.setattr(imports.time, "monotonic", lambda: t[0])
    sent = []
    monkeypatch.setattr(hub, "_emit", lambda d: sent.append((d["state"], d["bytes_done"])))
    imp = Import(id="imp_t", source="sd", state="copying")
    hub.update(imp)
    for i in range(10):                  # ten updates within a second: none goes out
        t[0] += 0.05
        imp.bytes_done += 1
        hub.update(imp)
    t[0] += 1.0
    imp.bytes_done += 1
    hub.update(imp)
    imp.state = "verifying"              # state changes always go out
    hub.update(imp)
    assert sent == [("copying", 0), ("copying", 11), ("verifying", 11)]


def test_unfinished_imports_fail_after_a_restart(service):
    imp = Import(id="imp_r", source="sd", state="copying")
    service.hub.update(imp)
    service.hub._live.clear()
    service.hub._mark_interrupted()
    got = service.hub.get("imp_r")
    assert got.state == "failed" and "restarted" in got.error
