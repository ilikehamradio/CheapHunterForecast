"""SD-card import (sdcard.py): reading card boot sectors, finding cards in a fake /sys, the helper's flow with
folders as cards, and the socket between the helper and the server. No real block device is ever opened."""
import errno
import json
import os
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

from chforecast import imports, sdcard
from chforecast.sdcard import BlockMounter, Card, DirMounter, Helper, SdClient


# --------------------------------------------------------------------------- boot sectors
def fat32_image(label=b"BROWNING   ", serial=0x1234ABCD, root_label=None) -> bytes:
    bps, spc, reserved, nfats, fatsz = 512, 8, 32, 2, 100
    bs = bytearray(512)
    bs[0:3] = b"\xeb\x58\x90"
    bs[3:11] = b"MSWIN4.1"
    struct.pack_into("<HBHB", bs, 11, bps, spc, reserved, nfats)
    struct.pack_into("<I", bs, 36, fatsz)
    struct.pack_into("<I", bs, 44, 2)                     # root cluster
    bs[66] = 0x29
    struct.pack_into("<I", bs, 67, serial)
    bs[71:82] = label
    bs[82:90] = b"FAT32   "
    bs[510:512] = b"\x55\xaa"
    img = bytearray((reserved + nfats * fatsz + spc) * bps)
    img[:512] = bs
    if root_label:
        off = (reserved + nfats * fatsz) * bps
        img[off:off + 11] = root_label
        img[off + 11] = 0x08
    return bytes(img)


def exfat_image(label="TRAILCAM", serial=0xCAFE0042) -> bytes:
    shift, cshift, heap, root = 9, 3, 64, 4
    bs = bytearray(512)
    bs[3:11] = b"EXFAT   "
    struct.pack_into("<I", bs, 88, heap)
    struct.pack_into("<I", bs, 96, root)
    struct.pack_into("<I", bs, 100, serial)
    bs[108], bs[109] = shift, cshift
    bs[510:512] = b"\x55\xaa"
    off = (heap + ((root - 2) << cshift)) << shift
    img = bytearray(off + (512 << cshift))
    img[:512] = bs
    img[off] = 0x81                                       # an allocation bitmap entry first
    e = off + 32
    img[e] = 0x83
    img[e + 1] = len(label)
    enc = label.encode("utf-16-le")
    img[e + 2:e + 2 + len(enc)] = enc
    return bytes(img)


def reader(b: bytes):
    return lambda off, n: b[off:off + n]


def test_probe_fat32():
    assert sdcard.probe(reader(fat32_image())) == {"fs": "vfat", "label": "BROWNING", "uuid": "1234-ABCD"}


def test_probe_fat32_prefers_the_root_directory_label():
    img = fat32_image(label=b"NO NAME    ", root_label=b"RENAMED    ")
    assert sdcard.probe(reader(img))["label"] == "RENAMED"
    assert sdcard.probe(reader(fat32_image(label=b"NO NAME    ")))["label"] is None


def test_probe_exfat():
    assert sdcard.probe(reader(exfat_image())) == {"fs": "exfat", "label": "TRAILCAM", "uuid": "CAFE-0042"}


def test_probe_other_things():
    assert sdcard.probe(reader(b"")) is None
    assert sdcard.probe(reader(bytes(4096))) is None
    ext = bytearray(4096)
    ext[1080:1082] = b"\x53\xef"                          # an ext4 superblock magic, no boot signature
    assert sdcard.probe(reader(bytes(ext))) is None


def mkfs(tool, args, path: Path):
    if not shutil.which(tool):
        pytest.skip(f"needs {tool}")
    r = subprocess.run([tool, *args, str(path)], capture_output=True, text=True)
    if r.returncode and tool == "mkfs.exfat":          # exfatprogs takes -L, the older exfat-utils -n
        args = ["-L" if a == "-n" else a for a in args]
        r = subprocess.run([tool, *args, str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("tool,args,fs", [("mkfs.fat", ["-F", "32", "-n", "CAM ONE", "-i", "1A2B3C4D"], "vfat"),
                                          ("mkfs.fat", ["-F", "16", "-n", "CAM16", "-i", "0BADF00D"], "vfat"),
                                          ("mkfs.exfat", ["-n", "Cam Two"], "exfat")])
def test_probe_real_formatter_output(tmp_path, tool, args, fs):
    """Images (plain files, never a device) made by the real formatters, checked against blkid where it's there."""
    img = tmp_path / "card.img"
    with open(img, "wb") as f:
        f.truncate(64 * 1024 * 1024)
    mkfs(tool, args, img)
    data = img.read_bytes()
    got = sdcard.probe(reader(data))
    assert got["fs"] == fs and got["label"] in ("CAM ONE", "CAM16", "Cam Two")
    if shutil.which("blkid"):
        r = subprocess.run(["blkid", "-p", "-o", "export", str(img)], capture_output=True, text=True)
        kv = dict(line.split("=", 1) for line in r.stdout.split() if "=" in line)
        if kv.get("UUID"):
            assert kv["UUID"].upper() == got["uuid"]


# --------------------------------------------------------------------------- finding cards in /sys
def fake_disk(sys: Path, name, devt, size_sectors, removable="1", parts=(), usb=False):
    base = sys / "devices" / ("usb1/1-1/host0" if usb else "platform") / name
    base.mkdir(parents=True)
    (base / "removable").write_text(removable + "\n")
    (base / "size").write_text(f"{size_sectors}\n")
    (base / "dev").write_text(devt + "\n")
    (sys / "block").mkdir(parents=True, exist_ok=True)
    (sys / "block" / name).symlink_to(base)
    (sys / "class" / "block").mkdir(parents=True, exist_ok=True)
    (sys / "class" / "block" / name).symlink_to(base)
    for pname, pdevt in parts:
        p = base / pname
        p.mkdir()
        (p / "partition").write_text("1\n")
        (p / "dev").write_text(pdevt + "\n")
        (p / "size").write_text(f"{size_sectors - 2048}\n")
        (sys / "class" / "block" / pname).symlink_to(p)


@pytest.fixture
def blk(tmp_path, monkeypatch):
    """A BlockMounter over a fake /sys whose device nodes are image files, opened as plain files."""
    root = tmp_path / "root"
    images = tmp_path / "images"
    images.mkdir()
    m = BlockMounter(sys_root=root, node_dir=tmp_path / "nodes", exclude_labels=("CHFPHOTOS",))
    busy = set()

    def node(name, devt):
        p = images / name
        if not p.exists():
            p.write_bytes(bytes(1024))
        return str(p)

    def open_excl(path):
        if Path(path).name in busy:
            raise OSError(errno.EBUSY, "busy")
        return os.open(path, os.O_RDONLY)
    monkeypatch.setattr(m, "node", node)
    monkeypatch.setattr(m, "_open_excl", open_excl)
    m.images, m.busy, m.root = images, busy, root / "sys"
    return m


def test_finds_a_removable_card(blk):
    fake_disk(blk.root, "sdb", "8:16", 62_333_952, parts=[("sdb1", "8:17")])
    (blk.images / "sdb1").write_bytes(fat32_image())
    cards = blk.scan()
    assert [(c.dev, c.label, c.fs, c.key) for c in cards] == [("sdb1", "BROWNING", "vfat", "vfat:1234-ABCD")]
    assert blk.present(cards[0])


def test_finds_a_usb_reader_and_a_card_without_partitions(blk):
    fake_disk(blk.root, "sdc", "8:32", 62_333_952, removable="0", usb=True)
    (blk.images / "sdc").write_bytes(exfat_image())
    assert [c.dev for c in blk.scan()] == ["sdc"]


def test_leaves_other_disks_alone(blk):
    fake_disk(blk.root, "sda", "8:0", 1_000_000_000, removable="0")              # an internal disk
    (blk.images / "sda").write_bytes(fat32_image())
    fake_disk(blk.root, "sdd", "8:48", 0, parts=[("sdd1", "8:49")])               # a reader without a card
    fake_disk(blk.root, "sde", "8:64", 62_333_952, parts=[("sde1", "8:65")])      # in use (mounted)
    (blk.images / "sde1").write_bytes(fat32_image(serial=5))
    blk.busy.add("sde")
    fake_disk(blk.root, "sdf", "8:80", 62_333_952, parts=[("sdf1", "8:81")])      # the photo drive itself
    (blk.images / "sdf1").write_bytes(exfat_image(label="CHFPHOTOS"))
    fake_disk(blk.root, "sdg", "8:96", 62_333_952, parts=[("sdg1", "8:97")])      # ext4: not a camera card
    fake_disk(blk.root, "sdh", "8:112", 5 * 1024 ** 4 // 512, parts=[("sdh1", "8:113")])   # 5 TB: a disk
    (blk.images / "sdh1").write_bytes(exfat_image(serial=9))
    fake_disk(blk.root, "loop0", "7:0", 1000)
    assert blk.scan() == []


def test_mmc_slot_counts_only_for_sd_cards(blk):
    fake_disk(blk.root, "mmcblk1", "179:32", 62_333_952, removable="0", parts=[("mmcblk1p1", "179:33")])
    (blk.root / "devices/platform/mmcblk1/device").mkdir()
    (blk.root / "devices/platform/mmcblk1/device/type").write_text("MMC\n")      # built-in eMMC
    (blk.images / "mmcblk1p1").write_bytes(fat32_image())
    assert blk.scan() == []
    (blk.root / "devices/platform/mmcblk1/device/type").write_text("SD\n")
    assert [c.dev for c in blk.scan()] == ["mmcblk1p1"]


def test_mount_is_read_only(blk, monkeypatch, tmp_path):
    """The real mount call: read-only, no exec, no devices, no setuid, no atime, and BLKROSET first."""
    calls, ioctls = [], []

    class FakeLibc:
        def mount(self, *a):
            calls.append(a)

        def umount(self, *a):
            calls.append(("umount",) + a)
    blk.libc = FakeLibc()

    def fake_ioctl(fd, req, arg):
        ioctls.append(req)
        return struct.pack("i", 0)
    monkeypatch.setattr(sdcard.fcntl, "ioctl", fake_ioctl)
    card = Card("vfat:1", "sdb1", "CAM", "vfat", "1", 100, "8:17")
    blk.mount(card, tmp_path / "mnt")
    src, target, fs, flags, opts = calls[0]
    assert fs == "vfat" and flags & sdcard.MS_RDONLY and flags & sdcard.MS_NOEXEC and flags & sdcard.MS_NODEV
    assert flags & sdcard.MS_NOSUID and flags & sdcard.MS_NOATIME
    assert "umask=0222" in opts
    assert ioctls[:2] == [sdcard.BLKROGET, sdcard.BLKROSET]
    assert blk.unmount(card, tmp_path / "mnt")
    assert calls[1][0] == "umount" and ioctls[-1] == sdcard.BLKROSET      # read-write flag put back as it was


# --------------------------------------------------------------------------- the helper, with folders as cards
def insert(cards: Path, name, label="BROWNING", uuid="AAAA-0001", n=3, fs="vfat"):
    d = cards / name
    (d / "files" / "DCIM" / "100MEDIA").mkdir(parents=True)
    (d / "card.json").write_text(json.dumps({"label": label, "uuid": uuid, "fs": fs}))
    for i in range(n):
        (d / "files" / "DCIM" / "100MEDIA" / f"IMAG{i:04d}.JPG").write_bytes(os.urandom(2000))
    return d


class Events:
    def __init__(self):
        self.msgs, self.cond = [], threading.Condition()

    def __call__(self, msg):
        with self.cond:
            self.msgs.append(msg)
            self.cond.notify_all()

    def imports(self, state=None):
        return [m["import"] for m in self.msgs if m.get("ev") == "import"
                and (state is None or m["import"]["state"] == state)]

    def wait(self, state, n=1, timeout=10):
        end = time.monotonic() + timeout
        with self.cond:
            while len(self.imports(state)) < n:
                left = end - time.monotonic()
                if left <= 0:
                    raise AssertionError(f"no {state!r} in {[m['import']['state'] for m in self.msgs if 'import' in m]}")
                self.cond.wait(left)
        return self.imports(state)[-1]


@pytest.fixture
def helper(tmp_path):
    cards = tmp_path / "cards"
    cards.mkdir()
    h = Helper(DirMounter(cards), mount_root=tmp_path / "mnt")
    ev = Events()
    h.send = ev
    h.cards, h.events, h.lib = cards, ev, tmp_path / "lib"
    h.handle({"op": "config", "enabled": True, "library": str(h.lib), "cameras": {}})
    yield h
    h.wait_idle()


def test_new_card_waits_for_a_camera_then_copies(helper):
    insert(helper.cards, "c1")
    helper.tick()
    d = helper.events.wait("detected")
    assert d["camera"] is None and d["card_label"] == "BROWNING" and d["safe_to_remove"]
    assert helper.assign(d["id"], "North feeder")
    done = helper.events.wait("done")
    assert done["camera"] == "North feeder" and done["files_done"] == 3 and done["safe_to_remove"]
    assert len(list((helper.lib / "North feeder").rglob("*.JPG"))) == 3
    states = [i["state"] for i in helper.events.imports() if i["id"] == d["id"]]
    assert states[0] == "detected" and "copying" in states and "verifying" in states and states[-1] == "done"
    copying = [i for i in helper.events.imports("copying") if i["id"] == d["id"]]
    assert copying and not copying[0]["safe_to_remove"]


def test_known_card_copies_by_itself_and_only_once(helper):
    helper.handle({"op": "config", "enabled": True, "library": str(helper.lib), "cameras": {"vfat:AAAA-0001": "east"}})
    insert(helper.cards, "c1")
    helper.tick()
    done = helper.events.wait("done")
    assert done["camera"] == "east" and done["files_done"] == 3
    helper.tick()
    helper.tick()                                          # still in: not imported again
    assert len(helper.events.imports("done")) == 1
    (helper.cards / "c1").rename(helper.cards.parent / "away")
    helper.tick()
    (helper.cards.parent / "away").rename(helper.cards / "c1")   # out and back in, same photos: skipped
    (helper.cards / "c1" / "files" / "DCIM" / "100MEDIA").joinpath("x.jpg").write_bytes(b"1")
    helper.tick()
    helper.wait_idle()
    second = helper.events.wait("done", n=2)
    assert (second["files_done"], second["files_skipped"]) == (1, 3)


def test_card_taken_out_while_waiting(helper):
    insert(helper.cards, "c1")
    helper.tick()
    helper.events.wait("detected")
    shutil.rmtree(helper.cards / "c1")
    helper.tick()
    c = helper.events.wait("cancelled")
    assert c["safe_to_remove"] and "taken out" in c["error"]


def test_cancel_while_waiting_and_while_copying(helper, tmp_path):
    insert(helper.cards, "c1")
    helper.tick()
    d = helper.events.wait("detected")
    helper.cancel(d["id"])
    assert helper.events.wait("cancelled")["id"] == d["id"]
    # a slow copy, cancelled halfway
    slow = Helper(DirMounter(helper.cards, slow=0.2), mount_root=tmp_path / "mnt2")
    ev = Events()
    slow.send = ev
    slow.handle({"op": "config", "enabled": True, "library": str(helper.lib), "cameras": {"vfat:BBBB-0002": "west"}})
    insert(helper.cards, "c2", uuid="BBBB-0002", n=20)
    slow.tick()
    c = ev.wait("copying")
    slow.cancel(c["id"])
    got = ev.wait("cancelled")
    assert got["safe_to_remove"] and got["files_done"] < 20
    assert slow.wait_idle()


def test_card_removed_mid_copy_fails_plainly(helper, monkeypatch):
    helper.handle({"op": "config", "enabled": True, "library": str(helper.lib), "cameras": {"vfat:AAAA-0001": "east"}})
    insert(helper.cards, "c1")
    real = imports.copy_verified

    def yank(src, *a, **k):
        if src.name == "IMAG0001.JPG":
            shutil.rmtree(helper.cards / "c1")
            raise OSError(errno.EIO, "Input/output error")
        return real(src, *a, **k)
    monkeypatch.setattr(imports, "copy_verified", yank)
    helper.tick()
    f = helper.events.wait("failed")
    assert f["files_done"] == 1 and f["safe_to_remove"] and "removed too early" in f["error"]
    assert "/" not in f["error"]


def test_nothing_happens_when_turned_off(helper):
    helper.handle({"op": "config", "enabled": False, "library": str(helper.lib), "cameras": {}})
    insert(helper.cards, "c1")
    helper.tick()
    assert helper.events.imports() == []


def test_library_must_be_on_the_drive(tmp_path):
    h = Helper(DirMounter(tmp_path), allowed_root=tmp_path / "drive")
    (tmp_path / "drive").mkdir()
    with pytest.raises(ValueError):
        h.handle({"op": "config", "enabled": True, "library": str(tmp_path / "elsewhere")})


# --------------------------------------------------------------------------- helper <-> server over the socket
def test_socket_round_trip(service, tmp_path, monkeypatch):
    sock = str(tmp_path / "run" / "sd.sock")
    cards = tmp_path / "cards"
    cards.mkdir()
    h = Helper(DirMounter(cards), mount_root=tmp_path / "mnt", scan_every=0.1)
    t = threading.Thread(target=h.run, args=(sock,), daemon=True)
    t.start()
    for _ in range(100):
        if os.path.exists(sock):
            break
        time.sleep(0.02)
    service.settings.sd_import = True
    client = SdClient(service.hub, service.sd_config, path=sock, retry=0.1)
    service.sd = client
    client.start()
    try:
        for _ in range(200):
            if client.connected and client.helper_ok:
                break
            time.sleep(0.02)
        assert client.status() == (True, None)
        insert(cards, "c1", label="SPYPOINT")
        imp = None
        for _ in range(300):
            a = service.hub.listing()
            imp = (a["recent"] or [None])[0]
            if imp and imp["state"] == "detected":
                break
            time.sleep(0.02)
        assert imp and imp["state"] == "detected" and imp["camera"] is None and imp["source"] == "sd"
        assert "card_key" not in imp
        assert client.assign(imp["id"], "ridge")
        for _ in range(300):
            got = service.hub.get(imp["id"])
            if got.state == "done":
                break
            time.sleep(0.02)
        assert got.state == "done" and got.files_done == 3 and got.camera == "ridge"
    finally:
        client.stop()
        h.stop()
        t.join(2)
    for _ in range(100):                                   # the server notices the add-on is gone
        if not client.connected:
            break
        time.sleep(0.05)
    assert client.status()[0] is False and "isn't running" in client.status()[1]


def test_not_running_is_explained(service):
    assert service.sd.status() == (False, sdcard.NOT_RUNNING)
