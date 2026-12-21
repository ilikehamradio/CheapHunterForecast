"""SD-card auto-import: a camera's card (or a USB card reader) plugged into the server is copied to the photo
library by itself. Opt-in, and only with the `sdcard` Compose profile.

Two parts, so the web-facing server never gets any privilege:

- The **helper** (`chforecast sdcard-helper`, the `sdcard` service in docker-compose.yml) runs without a network,
  as PUID with only CAP_SYS_ADMIN (to mount) and CAP_MKNOD (to make the card's device node), and is allowed to
  open SCSI/USB (major 8) and SD (major 179) block devices by device cgroup rules. It polls /sys/block (no udev on
  the host needed), probes new removable FAT/exFAT cards **read-only**, mounts them **read-only** (the block
  device is also switched to read-only first, BLKROSET), copies new photos and videos with imports.copy_tree, then
  unmounts. It never writes, renames or deletes anything on a card, and a card that is in use (mounted by the host
  or the container, like the boot disk or the photo drive) can't be opened exclusively and is left alone.
- The **client** (SdClient, in the server) talks to the helper over a Unix socket in a small shared volume: it
  sends the settings (on or off, the library folder, which camera each card belongs to) and passes the helper's
  progress to the import hub (imports.py) for the API and the web app.

Mounting is behind a small interface (scan, mount, unmount) so tests and the screenshots use DirMounter, which
treats folders as cards.
"""
from __future__ import annotations

import ctypes
import errno
import fcntl
import json
import logging
import os
import socket
import stat
import struct
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from . import hardware, imports
from .imports import Import, Tracker

log = logging.getLogger(__name__)

SOCKET_ENV = "CHF_SDCARD_SOCKET"
DEFAULT_SOCKET = "/run/chf/sdcard.sock"
SCAN_EVERY = 2.0
CARD_FS = ("vfat", "exfat")
MAX_CARD = 2 * 1024 ** 4            # SDXC tops out at 2 TB; bigger is a disk, not a card
CAP_SYS_ADMIN, CAP_MKNOD = 21, 27
BLKROSET, BLKROGET = 0x125D, 0x125E
MS_RDONLY, MS_NOSUID, MS_NODEV, MS_NOEXEC, MS_NOATIME = 1, 2, 4, 8, 1024
MNT_DETACH = 2
DISK_PREFIXES = ("sd", "mmcblk")
NOT_RUNNING = ("The SD-card add-on isn't running. It's a separate part of the server that needs to be started on "
               "purpose: see “SD-card import” in the setup guide.")


def socket_path() -> str:
    return os.environ.get(SOCKET_ENV) or DEFAULT_SOCKET


@dataclass
class Card:
    key: str               # "<fs>:<serial>", or "<fs>:<label>:<size>" without a serial
    dev: str               # kernel name, e.g. sdb1
    label: str | None
    fs: str
    uuid: str | None
    size: int
    devt: str = ""         # "major:minor"


# --------------------------------------------------------------------------- reading a card's boot sector
def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _label(raw: bytes) -> str | None:
    t = raw.decode("latin-1").rstrip(" \x00")
    return None if not t or t.upper() == "NO NAME" else t


def probe(read) -> dict | None:
    """What a partition holds, from its first sectors: {"fs", "label", "uuid"} for FAT12/16/32 and exFAT, None for
    anything else. read(offset, length) -> bytes reads the device (read-only)."""
    bs = read(0, 512)
    if len(bs) < 512 or bs[510:512] != b"\x55\xaa":
        return None
    if bs[3:11] == b"EXFAT   ":
        shift, cshift = bs[108], bs[109]
        if not 9 <= shift <= 12 or cshift > 25:
            return None
        sector = 1 << shift
        heap, root = _u32(bs, 88), _u32(bs, 96)
        serial = _u32(bs, 100)
        label = None
        if root >= 2:
            off = (heap + ((root - 2) << cshift)) * sector
            d = read(off, min(sector << cshift, 64 * 1024))
            for i in range(0, len(d) - 31, 32):
                t = d[i]
                if t == 0:
                    break
                if t == 0x83:
                    n = min(d[i + 1], 11)
                    label = d[i + 2:i + 2 + 2 * n].decode("utf-16-le", "replace").strip() or None
                    break
        return {"fs": "exfat", "label": label, "uuid": f"{serial >> 16:04X}-{serial & 0xFFFF:04X}"}
    bps, spc, reserved, nfats = _u16(bs, 11), bs[13], _u16(bs, 14), bs[16]
    if bps not in (512, 1024, 2048, 4096) or spc == 0 or spc & (spc - 1) or nfats == 0 or reserved == 0:
        return None
    root_entries, fat16 = _u16(bs, 17), _u16(bs, 22)
    if fat16 == 0:                                          # FAT32
        fat32 = _u32(bs, 36)
        if bs[66] not in (0x28, 0x29):
            return None
        serial, label = _u32(bs, 67), _label(bs[71:82]) if bs[66] == 0x29 else None
        first_data = reserved + nfats * fat32
        root_cluster = _u32(bs, 44)
        root_off = (first_data + (root_cluster - 2) * spc) * bps
        root_len = spc * bps
    else:                                                   # FAT12/16
        if bs[38] not in (0x28, 0x29):
            return None
        serial, label = _u32(bs, 39), _label(bs[43:54]) if bs[38] == 0x29 else None
        root_off = (reserved + nfats * fat16) * bps
        root_len = root_entries * 32
    d = read(root_off, min(root_len, 64 * 1024))
    for i in range(0, len(d) - 31, 32):
        first, attr = d[i], d[i + 11]
        if first == 0:
            break
        if first != 0xE5 and attr & 0x08 and attr != 0x0F:
            label = _label(d[i:i + 11]) or label
            break
    return {"fs": "vfat", "label": label, "uuid": f"{serial >> 16:04X}-{serial & 0xFFFF:04X}"}


def card_key(fs: str, uuid: str | None, label: str | None, size: int) -> str:
    return f"{fs}:{uuid}" if uuid else f"{fs}:{label or ''}:{size}"


# --------------------------------------------------------------------------- mounters
class DirMounter:
    """Folders as cards, for tests and the screenshots: every <dir>/<name>/ with a card.json ({"label", "uuid",
    "fs"}) is an inserted card, and its files/ folder is what a mount shows. Removing the folder removes the card.
    Mounting is pretend, and the folder is only ever read."""

    def __init__(self, root: Path, slow: float = 0.0):
        self.root = Path(root)
        self.slow = slow                  # seconds per file in the copy (screenshots show a copy in progress)

    def scan(self) -> list[Card]:
        out = []
        for d in sorted(self.root.iterdir()) if self.root.is_dir() else ():
            try:
                meta = json.loads((d / "card.json").read_text())
            except (OSError, ValueError):
                continue
            fs, uuid, label = meta.get("fs", "vfat"), meta.get("uuid"), meta.get("label")
            size = int(meta.get("size", 32 * 1024 ** 3))
            out.append(Card(card_key(fs, uuid, label, size), d.name, label, fs, uuid, size))
        return out

    def mount(self, card: Card, target: Path) -> Path:
        p = self.root / card.dev / "files"
        if not p.is_dir():
            raise OSError(errno.ENODEV, "card gone")
        return p

    def unmount(self, card: Card, target: Path) -> bool:
        return True

    def present(self, card: Card) -> bool:
        return (self.root / card.dev / "card.json").exists()


class _Libc:
    def __init__(self):
        self.lib = ctypes.CDLL(None, use_errno=True)
        self.lib.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p]
        self.lib.umount2.argtypes = [ctypes.c_char_p, ctypes.c_int]

    def mount(self, src: str, target: str, fs: str, flags: int, data: str):
        if self.lib.mount(src.encode(), target.encode(), fs.encode(), flags, data.encode()) != 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))

    def umount(self, target: str, flags: int = 0):
        if self.lib.umount2(target.encode(), flags) != 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))


class BlockMounter:
    """Real cards: /sys/block for what's plugged in, device nodes made in a private folder, read-only mounts."""

    def __init__(self, sys_root: Path | None = None, node_dir: Path | None = None, exclude_labels=()):
        self.sys = (sys_root or hardware.root()) / "sys"
        self.nodes = node_dir or Path(os.environ.get("CHF_SDCARD_NODES") or "/var/lib/chforecast/dev")
        self.exclude_labels = {x.upper() for x in exclude_labels if x}
        self.libc = None
        self._ro_before: dict[str, int] = {}

    # ---------------------------------------------------------------- finding cards
    def _read(self, p: Path) -> str:
        try:
            return p.read_text().strip()
        except OSError:
            return ""

    def removable(self, disk: str) -> bool:
        base = self.sys / "block" / disk
        if self._read(base / "removable") == "1":
            return True
        if disk.startswith("mmcblk"):
            return self._read(base / "device" / "type") == "SD"
        try:
            return "/usb" in os.path.realpath(base)
        except OSError:
            return False

    def partitions(self, disk: str) -> list[str]:
        base = self.sys / "block" / disk
        parts = sorted(p.name for p in base.iterdir() if p.name.startswith(disk) and (p / "partition").exists()) \
            if base.is_dir() else []
        return parts or [disk]

    def devt(self, disk: str, part: str) -> str:
        base = self.sys / "block" / disk
        return self._read((base / part if part != disk else base) / "dev")

    def size(self, disk: str, part: str) -> int:
        base = self.sys / "block" / disk
        try:
            return int(self._read((base / part if part != disk else base) / "size") or 0) * 512
        except ValueError:
            return 0

    def node(self, name: str, devt: str) -> str:
        """Make (or reuse) a block device node for major:minor in our private folder."""
        maj, _, mi = devt.partition(":")
        self.nodes.mkdir(parents=True, exist_ok=True)
        p = self.nodes / name
        want = os.makedev(int(maj), int(mi))
        try:
            st = p.lstat()
            if stat.S_ISBLK(st.st_mode) and st.st_rdev == want:
                return str(p)
            p.unlink()
        except FileNotFoundError:
            pass
        os.mknod(p, stat.S_IFBLK | 0o600, want)
        return str(p)

    def _open_excl(self, path: str) -> int:
        # O_EXCL on a block device: refused while anything (the host or another container) has it mounted
        return os.open(path, os.O_RDONLY | os.O_EXCL | os.O_CLOEXEC)

    def scan(self) -> list[Card]:
        out = []
        base = self.sys / "block"
        for disk in sorted(os.listdir(base)) if base.is_dir() else ():
            if not disk.startswith(DISK_PREFIXES) or not self.removable(disk):
                continue
            if not 0 < self.size(disk, disk) <= MAX_CARD:
                continue                      # an empty card reader reports size 0
            try:
                fd = self._open_excl(self.node(disk, self.devt(disk, disk)))
                os.close(fd)
            except OSError:
                continue                      # in use (mounted somewhere), or not allowed
            for part in self.partitions(disk):
                c = self._probe(disk, part)
                if c is not None:
                    out.append(c)
                    break                     # one card, its first FAT/exFAT partition
        return out

    def _probe(self, disk: str, part: str) -> Card | None:
        devt = self.devt(disk, part)
        if not devt:
            return None
        try:
            path = self.node(part, devt)
            fd = self._open_excl(path)
        except OSError:
            return None
        try:
            def read(off, n):
                return os.pread(fd, n, off)
            info = probe(read)
        except OSError:
            info = None
        finally:
            os.close(fd)
        if not info or info["fs"] not in CARD_FS:
            return None
        if (info["label"] or "").upper() in self.exclude_labels:
            return None                       # the photo drive itself, plugged in but not set up
        size = self.size(disk, part)
        return Card(card_key(info["fs"], info["uuid"], info["label"], size), part, info["label"], info["fs"],
                    info["uuid"], size, devt)

    def present(self, card: Card) -> bool:
        try:
            return int(self._read(self.sys / "class" / "block" / card.dev / "size") or 0) > 0
        except ValueError:
            return False

    # ---------------------------------------------------------------- mounting, read-only
    def mount(self, card: Card, target: Path) -> Path:
        self.libc = self.libc or _Libc()
        path = self.node(card.dev, card.devt)
        fd = self._open_excl(path)
        try:
            ro = struct.unpack("i", fcntl.ioctl(fd, BLKROGET, struct.pack("i", 0)))[0]
            self._ro_before[card.dev] = ro
            fcntl.ioctl(fd, BLKROSET, struct.pack("i", 1))   # the kernel refuses every write now
        finally:
            os.close(fd)
        target.mkdir(parents=True, exist_ok=True)
        uid, gid = os.getuid(), os.getgid()
        opts = f"uid={uid},gid={gid},umask=0222" + (",shortname=mixed,utf8" if card.fs == "vfat" else ",iocharset=utf8")
        try:
            self.libc.mount(path, str(target), card.fs, MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC | MS_NOATIME,
                            opts)
        except OSError:
            self._restore_ro(card)
            raise
        return target

    def unmount(self, card: Card, target: Path) -> bool:
        self.libc = self.libc or _Libc()
        ok = True
        try:
            self.libc.umount(str(target))
        except OSError as e:
            if e.errno == errno.EINVAL:       # not mounted
                pass
            else:
                ok = False
                try:
                    self.libc.umount(str(target), MNT_DETACH)
                except OSError:
                    pass
        self._restore_ro(card)
        return ok

    def _restore_ro(self, card: Card):
        before = self._ro_before.pop(card.dev, None)
        if before is None or before:
            return
        try:
            fd = os.open(self.node(card.dev, card.devt), os.O_RDONLY | os.O_CLOEXEC)
        except OSError:
            return                            # the card is gone
        try:
            fcntl.ioctl(fd, BLKROSET, struct.pack("i", 0))
        except OSError:
            pass
        finally:
            os.close(fd)


def capabilities() -> tuple[bool, str | None]:
    """Whether this process may mount and make device nodes (the helper's container settings are right)."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("CapEff:"):
                eff = int(line.split()[1], 16)
                if not eff >> CAP_SYS_ADMIN & 1 or not eff >> CAP_MKNOD & 1:
                    return False, ("The SD-card add-on is running without the permissions it needs to read cards. "
                                   "Use the sdcard part of docker-compose.yml exactly as it comes.")
                return True, None
    except OSError:
        pass
    return False, "The SD-card add-on couldn't check its permissions."


# --------------------------------------------------------------------------- the helper
class Helper:
    """Watches for cards and imports them, as the server tells it (enabled, library folder, cards' cameras)."""

    def __init__(self, mounter, mount_root: Path | None = None, allowed_root: Path | None = None,
                 scan_every: float = SCAN_EVERY, ok: bool = True, reason: str | None = None):
        self.mounter = mounter
        self.mount_root = Path(mount_root or "/var/lib/chforecast/cards")
        self.allowed_root = Path(allowed_root) if allowed_root else None
        self.scan_every = scan_every
        self.ok, self.reason = ok, reason
        self.enabled = False
        self.library: Path | None = None
        self.cameras: dict[str, str] = {}
        self.lock = threading.RLock()
        self.seen: dict[str, Card] = {}               # cards in the slots now
        self.imports: dict[str, Import] = {}          # by import id, the ones still of interest
        self.by_card: dict[str, str] = {}             # card key -> its import id while inserted
        self.cancels: dict[str, threading.Event] = {}
        self.jobs: dict[str, threading.Thread] = {}
        self.send = lambda msg: None                  # set by the socket server
        self._stop = threading.Event()
        self._n = 0

    # ---------------------------------------------------------------- from the server
    def handle(self, msg: dict) -> None:
        op = msg.get("op")
        if op == "config":
            with self.lock:
                self.enabled = bool(msg.get("enabled"))
                lib = msg.get("library")
                self.library = self._check_library(lib) if lib else None
                self.cameras = {str(k): str(v) for k, v in (msg.get("cameras") or {}).items()}
                waiting = [i for i in self.imports.values() if i.state == "detected" and i.camera is None]
            for imp in waiting:                         # a camera may have been set for a waiting card
                cam = self.cameras.get(imp.card_key or "")
                if cam:
                    self.assign(imp.id, cam)
            if self.enabled:
                self.tick()
        elif op == "assign":
            self.assign(str(msg.get("id")), msg.get("camera"))
        elif op == "cancel":
            self.cancel(str(msg.get("id")))
        elif op == "status":
            self.hello()

    def _check_library(self, lib: str) -> Path:
        p = Path(lib)
        if self.allowed_root is not None:
            root = self.allowed_root.resolve()
            if p.resolve() != root and root not in p.resolve().parents:
                raise ValueError("library outside the drive")
        return p

    def hello(self):
        self.send({"ev": "hello", "ok": self.ok, "reason": self.reason})
        with self.lock:
            imps = list(self.imports.values())
        for imp in imps:
            self.report(imp, True)

    def report(self, imp: Import, changed: bool) -> None:
        self.send({"ev": "import", "import": asdict(imp)})

    # ---------------------------------------------------------------- cards coming and going
    def tick(self) -> None:
        try:
            cards = {c.key: c for c in self.mounter.scan()} if self.ok else {}
        except OSError:
            log.exception("sdcard: scan failed")
            return
        with self.lock:
            busy = {self.imports[i].card_key for i in self.by_card.values() if i in self.imports
                    and self.imports[i].state in ("copying", "verifying")}
            for key, card in cards.items():
                if key not in self.seen:
                    self.seen[key] = card
                    if self.enabled:
                        self._inserted(card)
            for key in list(self.seen):
                if key not in cards and key not in busy:
                    self._removed(self.seen.pop(key))

    def _inserted(self, card: Card) -> None:
        imp = Import(id=imports.new_id(), source="sd", state="detected", card_label=card.label, card_key=card.key,
                     camera=self.cameras.get(card.key), safe_to_remove=True)
        self.imports[imp.id] = imp
        self.by_card[card.key] = imp.id
        log.info("sdcard: card %s found", card.label or "(no name)")
        self.report(imp, True)
        if imp.camera:
            self._start(imp, card)

    def _removed(self, card: Card) -> None:
        imp_id = self.by_card.pop(card.key, None)
        imp = self.imports.get(imp_id) if imp_id else None
        if imp is not None and imp.state == "detected":
            Tracker(imp, self.report).state("cancelled", error="The card was taken out before it was imported.",
                                            safe_to_remove=True)
        self._forget(imp_id)

    def _forget(self, imp_id):
        if imp_id and imp_id in self.imports and self.imports[imp_id].state in imports.FINAL \
                and imp_id not in self.by_card.values():
            self.imports.pop(imp_id, None)

    def assign(self, imp_id: str, camera) -> bool:
        with self.lock:
            imp = self.imports.get(imp_id)
            if imp is None or imp.state != "detected" or imp_id in self.jobs:
                return False
            try:
                imp.camera = imports.clean_camera(camera)
            except ValueError:
                return False
            card = self.seen.get(imp.card_key or "")
            if card is None:
                return False
            self.report(imp, True)
            self._start(imp, card)
            return True

    def cancel(self, imp_id: str) -> None:
        with self.lock:
            imp = self.imports.get(imp_id)
            if imp is None or imp.state in imports.FINAL:
                return
            ev = self.cancels.get(imp_id)
            if ev is not None:
                ev.set()
                return
            Tracker(imp, self.report).state("cancelled", safe_to_remove=True)

    def _start(self, imp: Import, card: Card) -> None:
        if self.library is None:
            Tracker(imp, self.report).state("failed", error="The server hasn't said where to put photos yet.",
                                            safe_to_remove=True)
            return
        ev = threading.Event()
        self.cancels[imp.id] = ev
        t = threading.Thread(target=self._job, args=(imp, card, ev, self.library), name=f"import-{imp.id}",
                             daemon=True)
        self.jobs[imp.id] = t
        t.start()

    def _job(self, imp: Import, card: Card, cancel: threading.Event, library: Path) -> None:
        tr = Tracker(imp, self.report)
        self._n += 1
        target = self.mount_root / f"card{self._n}"
        mounted = False
        try:
            tr.state("detected", safe_to_remove=False)
            src = self.mounter.mount(card, target)
            mounted = True
            slow = getattr(self.mounter, "slow", 0)
            if slow:
                tr.bytes = _slowed(tr.bytes, slow)
            imports.copy_tree(src, library, imp.camera, tr, cancel)
            safe = self.mounter.unmount(card, target)
            mounted = False
            tr.state("done", safe_to_remove=safe,
                     error=None if safe else "Copied, but the card couldn't be let go cleanly: wait a minute "
                                             "before taking it out.")
        except imports.Cancelled:
            safe = self._unmount(card, target) if mounted else True
            tr.state("cancelled", safe_to_remove=safe)
        except imports.ImportError_ as e:
            safe = self._unmount(card, target) if mounted else True
            tr.state("failed", error=str(e), safe_to_remove=safe)
        except OSError as e:
            gone = not self.mounter.present(card)
            safe = self._unmount(card, target) if mounted else True
            if mounted or gone:
                msg = imports.plain_os_error(e, removed=gone)
            elif e.errno == errno.EBUSY:
                msg = ("The card is in use by the computer itself (it may have opened it automatically). Take it "
                       "out, turn off automatic opening of drives, and put it back.")
            else:
                msg = "The card couldn't be opened. It may be damaged, or not a camera card."
            log.warning("sdcard: import %s failed: %s", imp.id, e)
            tr.state("failed", error=msg, safe_to_remove=safe or gone)
        except Exception:
            log.exception("sdcard: import %s failed", imp.id)
            safe = self._unmount(card, target) if mounted else True
            tr.state("failed", error="Something went wrong while copying. Photos copied so far are kept.",
                     safe_to_remove=safe)
        finally:
            with self.lock:
                self.cancels.pop(imp.id, None)
                self.jobs.pop(imp.id, None)
                if card.key not in self.seen or self.by_card.get(card.key) != imp.id:
                    self._forget(imp.id)

    def _unmount(self, card, target) -> bool:
        try:
            return self.mounter.unmount(card, target)
        except OSError:
            return False

    def wait_idle(self, timeout: float = 10) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                jobs = list(self.jobs.values())
            if not jobs:
                return True
            for t in jobs:
                t.join(max(0.0, end - time.monotonic()))
        return False

    # ---------------------------------------------------------------- the loop and the socket
    def run(self, path: str) -> None:
        srv = _listen(path)
        threading.Thread(target=self._accept, args=(srv,), name="sdcard-socket", daemon=True).start()
        log.info("sdcard helper: watching for cards (%s)", "ready" if self.ok else self.reason)
        while not self._stop.is_set():
            if self.enabled:
                self.tick()
            self._stop.wait(self.scan_every)

    def stop(self):
        self._stop.set()

    def _accept(self, srv: socket.socket) -> None:
        current = {"conn": None}
        while not self._stop.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            old = current["conn"]
            if old is not None:
                try:
                    old.close()
                except OSError:
                    pass
            current["conn"] = conn
            wlock = threading.Lock()

            def send(msg, conn=conn):
                data = (json.dumps(msg, separators=(",", ":")) + "\n").encode()
                with wlock:
                    try:
                        conn.sendall(data)
                    except OSError:
                        pass
            self.send = send
            threading.Thread(target=self._serve, args=(conn,), name="sdcard-client", daemon=True).start()
            self.hello()

    def _serve(self, conn: socket.socket) -> None:
        f = conn.makefile("r", encoding="utf-8")
        try:
            for line in f:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    try:
                        self.handle(msg)
                    except Exception:
                        log.exception("sdcard helper: bad message")
        except OSError:
            pass


def _slowed(fn, delay):
    def wrapped(n):
        time.sleep(delay * n / imports.CHUNK)
        fn(n)
    return wrapped


def _listen(path: str) -> socket.socket:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        p.unlink()
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o117)
    try:
        srv.bind(str(p))
    finally:
        os.umask(old)
    os.chmod(p, 0o660)
    srv.listen(2)
    return srv


def run_helper(demo_cards: str | None = None) -> None:
    """`chforecast sdcard-helper`: the sdcard service's process."""
    from . import storage
    label = os.environ.get("DRIVE_LABEL") or storage.DEFAULT_LABEL
    if demo_cards:
        mounter, ok, reason = DirMounter(Path(demo_cards), slow=float(os.environ.get("CHF_DEMO_SLOW") or 0)), True, None
        mount_root = Path(demo_cards) / ".mounts"
    else:
        ok, reason = capabilities()
        mounter = BlockMounter(exclude_labels=(label,))
        mount_root = None
    allowed = storage.drive_dir()
    helper = Helper(mounter, mount_root=mount_root, allowed_root=allowed if allowed.exists() else None, ok=ok,
                    reason=reason)
    helper.run(socket_path())


# --------------------------------------------------------------------------- the server's side
class SdClient:
    """In the server: keeps a connection to the helper, sends it the settings, passes its imports to the hub."""

    def __init__(self, hub, config, path: str | None = None, retry: float = 5.0):
        self.hub = hub
        self.config = config                    # () -> {"enabled", "library", "cameras"}
        self.path = path or socket_path()
        self.retry = retry
        self.connected = False
        self.helper_ok: bool | None = None
        self.helper_reason: str | None = None
        self._sock: socket.socket | None = None
        self._wlock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.labels: dict[str, str | None] = {}   # card key -> label, for the web app
        hub.cancel_handlers["sd"] = self.cancel

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="sdcard-client", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        s = self._sock
        if s is not None:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def status(self) -> tuple[bool, str | None]:
        """(supported, reason) for the API's auto_import block."""
        if not self.connected:
            return False, NOT_RUNNING
        if self.helper_ok is False:
            return False, self.helper_reason or NOT_RUNNING
        return True, None

    def send(self, msg: dict) -> bool:
        s = self._sock
        if s is None:
            return False
        data = (json.dumps(msg, separators=(",", ":")) + "\n").encode()
        with self._wlock:
            try:
                s.sendall(data)
                return True
            except OSError:
                return False

    def push_config(self) -> bool:
        return self.send({"op": "config", **self.config()})

    def assign(self, imp_id: str, camera: str) -> bool:
        return self.send({"op": "assign", "id": imp_id, "camera": camera})

    def cancel(self, imp_id: str) -> bool:
        return self.send({"op": "cancel", "id": imp_id})

    def _loop(self):
        while not self._stop.is_set():
            if os.path.exists(self.path):
                try:
                    self._session()
                except OSError:
                    pass
                finally:
                    self._disconnected()
            self._stop.wait(self.retry)

    def _session(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(self.path)
        self._sock = s
        self.connected = True
        log.info("sdcard: connected to the SD-card add-on")
        self.push_config()
        f = s.makefile("r", encoding="utf-8")
        for line in f:
            if self._stop.is_set():
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            ev = msg.get("ev") if isinstance(msg, dict) else None
            if ev == "hello":
                self.helper_ok, self.helper_reason = bool(msg.get("ok")), msg.get("reason")
            elif ev == "import" and isinstance(msg.get("import"), dict):
                try:
                    imp = Import.from_dict(msg["import"])
                except TypeError:
                    continue
                if imp.source != "sd" or imp.state not in imports.STATES:
                    continue
                if imp.card_key:
                    self.labels[imp.card_key] = imp.card_label
                self.hub.update(imp)

    def _disconnected(self):
        was = self.connected
        self.connected = False
        self._sock = None
        self.helper_ok = None
        if was:
            log.warning("sdcard: lost the SD-card add-on")
            listing = self.hub.listing()
            for d in [listing["active"]] + listing["recent"]:
                if d and d["source"] == "sd" and d["state"] in imports.ACTIVE:
                    imp = self.hub.get(d["id"])
                    if imp is not None and imp.state in imports.ACTIVE:
                        imp.state, imp.finished_at = "failed", imports.utcnow()
                        imp.error = "The SD-card add-on stopped during this import. Files copied before it are kept."
                        self.hub.update(imp)
