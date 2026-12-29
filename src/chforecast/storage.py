"""Where photos are kept: an external drive (a USB flash drive or hard disk), or the server's own disk.

In Docker the drive is a named volume backed by the device (docker-compose.yml, `DRIVE=photo-drive`), mounted at
/drive. Without one, /drive is an ordinary named volume on the server's own disk. Either way the layout is:

    /drive/CheapHunter/photos/<camera>/...   the photo library (the photo source "local:/drive/CheapHunter/photos")
    /drive/CheapHunter/inbox/                the SFTP inbox (sftp.py); uploads are sorted into the library

The drive counts as "present" when /drive is a whole filesystem from a device (the mount's root is "/" and its
source a /dev node), which a plain Docker volume never is. Health is checked by writing and reading back a small
file now and then, plus the mount's own read-only flag (a drive with errors is often switched to read-only).

Whether those photos outlast an update (keeping): in a container, a /drive with nothing mounted on it is the
container's own writable layer, which Docker throws away when the container is replaced (a stack update, a
recreate). A named volume, a host folder or a whole drive lasts. An anonymous volume (Docker's 64-hex-digit name,
what the image's VOLUME gives a stack without a /drive line) is kept by `docker compose up`, but Portainer's
"Update the stack" (tested with 2.45), removing the stack and `docker run` again all start an empty one, leaving
the photos behind in an unused volume: so it's warned about too, in its own words.
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import hardware

BASE_NAME = "CheapHunter"
DRIVE_FS = {"exfat", "vfat", "msdos", "ext4", "ext3", "ext2", "ntfs3", "ntfs", "fuseblk", "btrfs", "xfs", "f2fs"}
FS_NAMES = {"exfat": "exFAT", "vfat": "FAT32", "msdos": "FAT", "ext4": "ext4", "ext3": "ext3", "ext2": "ext2",
            "ntfs3": "NTFS", "ntfs": "NTFS", "fuseblk": "NTFS", "btrfs": "Btrfs", "xfs": "XFS", "f2fs": "F2FS"}
LOW_FRACTION = 0.05          # low space: under 5 % free...
LOW_BYTES = 2 * 1024 ** 3    # ...or under 2 GB free
HEALTH_EVERY = 30            # seconds between write checks
DEFAULT_LABEL = "CHFPHOTOS"


def drive_dir() -> Path:
    return Path(os.environ.get("CHF_DRIVE_DIR") or "/drive")


def storage_root(s) -> Path:
    """/drive/CheapHunter in Docker; outside Docker (no /drive), a folder in DATA_DIR."""
    d = drive_dir()
    if os.environ.get("CHF_DRIVE_DIR") or d.is_dir():      # the entrypoint makes CheapHunter/ there, as PUID's
        return d / BASE_NAME
    return Path(s.data_dir) / "storage"


def library_dir(s) -> Path:
    return storage_root(s) / "photos"


def inbox_dir(s) -> Path:
    return storage_root(s) / "inbox"


def library_source(s) -> str:
    return "local:" + str(library_dir(s))


def staging_dir(s) -> Path:
    """Where SD-card and SFTP-inbox photos wait on their way to the default storage when that's somewhere else
    (forward.py): each photo is deleted here once it's verified there."""
    return storage_root(s) / "staging"


def import_dir(s) -> Path:
    """Where SD-card and SFTP-inbox imports are copied: the photo library when it's the default storage, else the
    staging folder (forward.py sends them on to the default storage)."""
    from .storages import norm
    return library_dir(s) if norm(s.source or "") == norm(library_source(s)) else staging_dir(s)


def ensure_dirs(s) -> None:
    for d in (library_dir(s), inbox_dir(s), import_dir(s)):
        d.mkdir(parents=True, exist_ok=True)


@dataclass
class Mount:
    point: str
    root: str
    fstype: str
    source: str
    options: set


def _unescape(v: str) -> str:
    # mountinfo escapes space, tab, newline and backslash as \040 etc.
    return v.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def mounts(base: Path | None = None) -> list[Mount]:
    base = base or hardware.root()
    try:
        text = (base / "proc/self/mountinfo").read_text(errors="replace")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        left, sep, right = line.partition(" - ")
        f, r = left.split(), right.split()
        if not sep or len(f) < 6 or len(r) < 2:
            continue
        opts = set(f[5].split(",")) | set((r[2] if len(r) > 2 else "").split(","))
        out.append(Mount(point=_unescape(f[4]), root=_unescape(f[3]), fstype=r[0], source=_unescape(r[1]),
                         options=opts))
    return out


def mount_of(path: Path, base: Path | None = None) -> Mount | None:
    p = str(path).rstrip("/") or "/"
    found = [m for m in mounts(base) if m.point == p]
    return found[-1] if found else None             # the last one is on top


ANON_ROOT = re.compile(r"/volumes/[0-9a-f]{64}/_data$")   # an anonymous Docker or Podman volume's folder
HOWTO = "keep-your-photos-when-you-update"
HOWTO_TITLE = "Keep your photos when you update"
LAYER_TEXT = "Your photos aren't on a lasting volume and will be lost when the server updates."
ANON_TEXT = ("Your photos are on a Docker volume without a name. Updating the stack in Portainer, or removing it, starts "
             "an empty one, so they'd be gone from the server.")
# most photos are somewhere else (SFTP, a cloud, a NAS), but some are on the server too
SOME_TEXT = {
    "layer": "Some photos are kept on this server itself, not on a lasting volume, and those will be lost when the "
             "server updates. Photos in your other storage aren't affected.",
    "anonymous": "Some photos are kept on this server itself, on a Docker volume without a name. Updating the stack in "
                 "Portainer, or removing it, starts an empty one, so those would be gone. Photos in your other storage "
                 "aren't affected.",
}
# none are: only what would happen if photos were kept here
IF_TEXT = {
    "layer": "No photos are kept on this server now. If you keep some here, add a photos volume first: without one, "
             "they'd be lost when the server updates.",
    "anonymous": "No photos are kept on this server now. If you keep some here, give the photos volume a name first: "
                 "without one, updating the stack in Portainer, or removing it, would lose them.",
}


def in_container(base: Path | None = None) -> bool:
    base = base or hardware.root()
    return (base / ".dockerenv").exists() or (base / "run/.containerenv").exists()


def covering(path: Path, ms: list[Mount]) -> Mount | None:
    """The mount a path is on: the deepest mount point that is the path or one of its parents (the last of equals:
    the one on top)."""
    p = str(path).rstrip("/") or "/"
    best = None
    for m in ms:
        pt = m.point.rstrip("/") or "/"
        if pt == "/" or p == pt or p.startswith(pt + "/"):
            if best is None or len(pt) >= len(best.point.rstrip("/") or "/"):
                best = m
    return best


def keeping(s, base: Path | None = None) -> str | None:
    """Whether photos kept on this server outlast an update: "lasting" (a named volume, a host folder or a drive),
    "anonymous" (a Docker volume without a name: Portainer's update starts an empty one), "layer" (inside the
    container itself: lost when it's replaced),
    or None when there's no mount table to tell (not Linux). Outside a container the computer's own disk is lasting."""
    ms = mounts(base)
    if not ms:
        return None
    worst = "lasting"
    for p in (storage_root(s), library_dir(s), inbox_dir(s), staging_dir(s)):
        m = covering(p, ms)
        if m is None:
            return None
        if (m.point.rstrip("/") or "/") == "/":
            if in_container(base) or m.fstype == "overlay":
                return "layer"
        elif ANON_ROOT.search(m.root):
            worst = "anonymous"
    return worst


def _has_files(root: Path) -> bool:
    for _dir, _subs, files in os.walk(root):
        if any(not f.startswith(".chf") for f in files):
            return True
    return False


class Drive:
    """The drive's state for Settings and /api/v1/admin/storage, with a cached health check."""

    def __init__(self, s):
        self.s = s
        self._lock = threading.Lock()
        self._health: tuple[float, str] | None = None

    def mount(self) -> Mount | None:
        m = mount_of(drive_dir())
        if m and m.root == "/" and m.source.startswith("/dev/") and m.fstype in DRIVE_FS:
            return m
        return None

    def keeping(self) -> str | None:
        return keeping(self.s)

    def _risk(self) -> tuple[str | None, bool]:
        """(what to say about photos an update would lose, whether any are really at risk). They are when the default
        storage is the photo library, or photo files are on the server's own volume. With the default storage somewhere
        else, the SFTP inbox and SD cards only pass through here (forward.py), so having them on isn't enough."""
        k = self.keeping()
        if k not in ("layer", "anonymous"):
            return None, False
        from .storages import norm
        if norm(self.s.source or "") == norm(library_source(self.s)):
            return LAYER_TEXT if k == "layer" else ANON_TEXT, True
        if _has_files(storage_root(self.s)):
            return SOME_TEXT[k], True
        return IF_TEXT[k], False

    def at_risk(self) -> dict | None:
        """The web app's warning when photos could be lost on an update: they're kept inside the container itself or
        on an anonymous volume. None when no photos are there (they're on SFTP, a cloud, a folder of your own)."""
        text, real = self._risk()
        if not real:
            return None
        return {"message": text, "fix": "Add a photos volume", "howto": HOWTO, "howto_title": HOWTO_TITLE}

    def label(self) -> str:
        return (os.environ.get("DRIVE_LABEL") or DEFAULT_LABEL).strip()[:32]

    def health(self, m: Mount | None) -> str:
        """ok | read_only | error. Writes and reads back a small file at most every HEALTH_EVERY seconds."""
        if m is not None and "ro" in m.options:
            return "read_only"
        with self._lock:
            if self._health and time.monotonic() - self._health[0] < HEALTH_EVERY:
                return self._health[1]
            state = self._probe()
            self._health = (time.monotonic(), state)
            return state

    def _probe(self) -> str:
        root = storage_root(self.s)
        try:
            root.mkdir(parents=True, exist_ok=True)
            p = root / ".chf-health"
            data = os.urandom(16)
            with open(p, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            ok = p.read_bytes() == data
            p.unlink()
            return "ok" if ok else "error"
        except OSError as e:
            import errno
            return "read_only" if e.errno in (errno.EROFS, errno.EACCES, errno.EPERM) else "error"

    def space(self) -> tuple[int | None, int | None]:
        try:
            st = os.statvfs(storage_root(self.s) if storage_root(self.s).exists() else drive_dir())
        except OSError:
            return None, None
        return st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize

    def status(self) -> dict:
        """The contract's `drive` object (docs/api.md): only a real drive is "present"."""
        m = self.mount()
        if m is None:
            return {"present": False, "label": None, "fs": None, "total_bytes": None, "free_bytes": None,
                    "low_space": False}
        total, free = self.space()
        return {"present": True, "label": self.label(), "fs": FS_NAMES.get(m.fstype, m.fstype),
                "total_bytes": total, "free_bytes": free, "low_space": low_space(total, free)}

    def details(self) -> dict:
        """More for the web app: where photos go without a drive, health in plain words."""
        st = self.status()
        m = self.mount()
        total, free = (st["total_bytes"], st["free_bytes"]) if st["present"] else self.space()
        h = self.health(m) if st["present"] or storage_root(self.s).parent.exists() else "error"
        return {**st, "health": h, "health_text": HEALTH_TEXT[h], "where_total_bytes": total,
                "where_free_bytes": free, "where_low_space": low_space(total, free),
                "library": str(library_dir(self.s)), "inbox": str(inbox_dir(self.s)),
                "library_source": library_source(self.s),
                "uses_library": self.s.source.rstrip("/") == library_source(self.s),
                "keeping": (k := self.keeping()),
                "keeping_text": (risk := self._risk())[0], "photos_here": risk[1],
                "keeping_howto": HOWTO if k in ("layer", "anonymous") else None}


HEALTH_TEXT = {
    "ok": "Healthy: photos can be saved.",
    "read_only": "Read-only: the drive stopped accepting new photos, usually after an error. Unplug it, check it on "
                 "a computer, and plug it back in.",
    "error": "Not responding: the server can't write to it. Check the cable, or unplug it and plug it back in.",
}


def low_space(total: int | None, free: int | None) -> bool:
    if not total or free is None:
        return False
    return free < LOW_BYTES or free < total * LOW_FRACTION
