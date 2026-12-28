"""Photo sources: where the user's trail-camera photos live. Read-only: sources never write or delete."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..profiles import UBIA_THUMB_RE
from . import pool

log = logging.getLogger(__name__)

DATE_DIR = re.compile(r"^\d{1,4}[-_.]\d{1,2}[-_.]\d{1,4}$")
CARD_DIR = re.compile(r"^(dcim|\d{3}[a-z0-9_]{5})$", re.I)   # a memory card's DCIM/ and its 100MEDIA-style folders
TOP = "/"                  # the folder key of the top of a storage: no real folder can be named this
TOP_CAMERA = "main"        # the camera the top was read as before it waited for a pick ("Main camera")
SAMPLE_FILES = 60_000      # the folder picker's preview reads at most this many files...
SAMPLE_DEPTH = 5           # ...this many folders deep...
SAMPLE_SECONDS = 90        # ...for at most this long, so a slow cloud folder still answers


@dataclass(frozen=True)
class Entry:
    path: str        # relative, '/'-separated
    size: int


def _plain(path: str) -> bool:
    """A path whose '/'-separated pieces are exactly its PurePosixPath parts (nothing for pathlib to tidy: no
    leading or trailing '/', no '//' and no '.' pieces), so a split gives what pathlib gives, 10x faster on a
    listing of 300,000 photos."""
    return (bool(path) and path != "." and not path.startswith(("/", "./")) and not path.endswith(("/", "/."))
            and "//" not in path and "/./" not in path)


def path_parts(path: str) -> tuple[str, ...]:
    """PurePosixPath(path).parts."""
    return tuple(path.split("/")) if _plain(path) else PurePosixPath(path).parts


def parent_and_name(path: str) -> tuple[str, str]:
    """(str(PurePosixPath(path).parent), PurePosixPath(path).name)."""
    if _plain(path):
        head, sep, name = path.rpartition("/")
        return (head if sep else "."), name
    p = PurePosixPath(path)
    return str(p.parent), p.name


def wanted(path: str, names_in_dir: set[str]) -> bool:
    if _plain(path):
        parts = path.split("/")
        dirs, name = parts[:-1], parts[-1]
    else:
        p = PurePosixPath(path)
        dirs, name = p.parts[:-1], p.name
    if any(part.startswith((".", "_")) for part in dirs):
        return False
    if name.startswith(".") or not name.lower().endswith((".jpg", ".jpeg")):
        return False          # hidden files: a Mac's "._IMG_0001.JPG" beside each photo on a shared drive isn't one
    if UBIA_THUMB_RE.match(name) and name[:-4] + "H.jpg" in names_in_dir:
        return False          # thumbnail of a full-size photo that's also there
    return True


def top_like(name: str) -> bool:
    """A folder at the top that is part of the top, not a camera: a dated card dump ('10-03-2026/') or a memory
    card's own folders (DCIM/100MEDIA, or 100MEDIA copied by itself)."""
    return bool(DATE_DIR.match(name) or CARD_DIR.match(name))


def camera_of(path: str) -> str:
    """The top folder of a photo (one folder per camera). Photos right at the top, in dated folders there or in a
    card's DCIM-style folders there are the top of the storage: TOP, which no real folder can be called (a folder
    named 'main' is a camera folder like any other)."""
    if "/" not in path:
        return TOP                        # right at the top (pathlib: one part, or none)
    parts = path_parts(path)
    if len(parts) < 2 or top_like(parts[0]):
        return TOP
    return parts[0]


def default_camera(folder: str) -> str:
    """The camera a top folder is read as when none is picked for it: the camera named like it. The top of a
    storage has none of its own (it waits for a pick); a server from before that read it as TOP_CAMERA."""
    return TOP_CAMERA if folder == TOP else folder


def nice_name(cam: str) -> str:
    """A readable name made from a folder or camera id: '_' as spaces, lower-case words capitalized, everything
    else as it is ('north_ridge' -> 'North Ridge', 'DCIM' stays 'DCIM', 'McCoy' stays 'McCoy')."""
    words = cam.replace("_", " ").split(" ")
    return " ".join(w[:1].upper() + w[1:] if w.islower() else w for w in words)


def camera_name(cam: str) -> str:
    """The name a new camera gets (pipeline.ensure_camera), for the picker's preview."""
    return "Main camera" if cam in (TOP, TOP_CAMERA) else nice_name(cam)


def camera_summary(entries) -> list[dict]:
    """How the photos would be read as cameras (camera_of): per camera its photos and, for the top (TOP), how many
    dated or card folders and loose photos at the top it's made of. Biggest first."""
    photos, dates, loose = Counter(), {}, Counter()
    for e in entries:
        cam = camera_of(e.path)
        photos[cam] += 1
        parts = path_parts(e.path)
        if cam == TOP:
            if len(parts) < 2:
                loose[cam] += 1
            else:
                dates.setdefault(cam, set()).add(parts[0])
    return [{"id": default_camera(c), "name": camera_name(c), "photos": n, "date_folders": len(dates.get(c, ())),
             "loose": loose[c]} for c, n in sorted(photos.items(), key=lambda x: (-x[1], x[0]))]


def wrapper_folder(entries) -> dict | None:
    """The "did you mean the folder inside?" check: no photos right in the chosen folder, all of them inside one
    subfolder, and inside it they'd be read as two or more cameras. Then that subfolder is most likely the one
    that holds one folder per camera, and the chosen folder is a wrapper above it."""
    tops = set()
    for e in entries:
        parts = path_parts(e.path)
        if len(parts) < 2:
            return None
        tops.add(parts[0])
        if len(tops) > 1:
            return None
    if not tops:
        return None
    top = tops.pop()
    inner = camera_summary([Entry(e.path[len(top) + 1:], e.size) for e in entries])
    return {"folder": top, "cameras": inner} if len(inner) >= 2 else None


def spec_parts(spec: str) -> tuple[str, str] | None:
    """('local', '/a/b') or ('rclone:remote', 'a/b') of a photo source, paths without a trailing '/'."""
    if spec.startswith("local:"):
        return "local", "/" + spec[len("local:"):].strip("/")
    if spec.startswith("rclone:") and spec.count(":") >= 2:
        _, name, path = spec.split(":", 2)
        return "rclone:" + name, path.strip("/")
    return None


def root_relation(old: str, new: str) -> tuple[str, str] | None:
    """How stored paths (relative to the old source's folder) become relative to the new one, when the new
    folder is exactly one level below the old one, ('strip', X): the new folder is old/X, or one level above
    it, ('add', X): the old folder is new/X. None otherwise (the same folder, another place, or further)."""
    a, b = spec_parts(old), spec_parts(new)
    if not a or not b or a[0] != b[0] or a[1] == b[1]:
        return None
    pa, pb = PurePosixPath(a[1] or "."), PurePosixPath(b[1] or ".")
    if pb.parent == pa and pb.name:
        return "strip", pb.name
    if pa.parent == pb and pa.name:
        return "add", pa.name
    return None


def top_keys(items) -> set[str]:
    """The top folders as cameras are read from them (camera_of): (name, is a folder) pairs of a storage's top
    level -> folder names, and TOP for dated and card folders and photos at the top. Hidden and '_' folders left
    out."""
    out = set()
    for name, is_dir in items:
        if is_dir:
            if not name.startswith((".", "_")):
                out.add(TOP if top_like(name) else name)
        elif name.lower().endswith((".jpg", ".jpeg")) and not name.startswith("."):
            out.add(TOP)
    return out


def _filter(entries: list[Entry]) -> list[Entry]:
    by_dir: dict[str, set[str]] = {}
    split = [parent_and_name(e.path) for e in entries]
    for d, name in split:
        by_dir.setdefault(d, set()).add(name)
    return sorted((e for e, (d, _) in zip(entries, split) if wanted(e.path, by_dir[d])), key=lambda e: e.path)


class LocalSource:
    def __init__(self, root: str):
        self.root = Path(root)

    def describe(self) -> str:
        return f"local folder {self.root}"

    def list(self) -> list[Entry]:
        """Every photo in the folder. Raises when the folder isn't there (a drive unplugged, a share not mounted)
        or a folder in it can't be read: a listing missing photos would look like they were deleted (Sync)."""
        if not self.root.is_dir():
            raise FileNotFoundError(f"the photo folder isn't there: {self.root}")

        def fail(e: OSError):
            raise RuntimeError(f"couldn't read the folder {e.filename or self.root}: {e.strerror or e}") from e
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root, onerror=fail):
            dirnames[:] = [d for d in dirnames if not d.startswith((".", "_"))]
            for fn in filenames:
                full = Path(dirpath) / fn
                try:
                    out.append(Entry(full.relative_to(self.root).as_posix(), full.stat().st_size))
                except OSError:
                    continue
        return _filter(out)

    def sample(self, max_files: int = SAMPLE_FILES, max_depth: int = SAMPLE_DEPTH) -> tuple[list[Entry], bool]:
        """A quick listing for the folder picker's preview: at most max_files files, max_depth folders deep.
        Returns (entries, cut short)."""
        out, cut = [], False
        for dirpath, dirnames, filenames in os.walk(self.root):
            depth = len(Path(dirpath).relative_to(self.root).parts)
            dirnames[:] = sorted(d for d in dirnames if not d.startswith((".", "_")))
            if depth >= max_depth:
                cut = cut or bool(dirnames)
                dirnames[:] = []
            for fn in sorted(filenames):
                if len(out) >= max_files:
                    return _filter(out), True
                full = Path(dirpath) / fn
                try:
                    out.append(Entry(full.relative_to(self.root).as_posix(), full.stat().st_size))
                except OSError:
                    continue
        return _filter(out), cut

    def top(self) -> set[str]:
        """The top folders (top_keys): one look at the top level, nothing deeper."""
        with os.scandir(self.root) as it:
            return top_keys((e.name, e.is_dir()) for e in it)

    def file(self, path: str) -> Path:
        """Where a photo is on this computer; never outside the folder (.., an absolute path, a link that leads out)."""
        full = (self.root / path).resolve()
        if self.root.resolve() not in full.parents:
            raise ValueError(f"path outside the source: {path}")
        return full

    def read(self, path: str) -> bytes:
        return self.file(path).read_bytes()


class RcloneSource:
    """An rclone remote (SFTP, SMB, WebDAV, Nextcloud, S3, B2, read-only Google Drive or OneDrive; connect.problem()
    decides which kinds are used).
    The remote is configured once with `rclone config` (stored in /data/rclone/rclone.conf)."""

    shared = True                  # read photos through one long-lived connection (pool.py)

    def __init__(self, remote: str, config: Path | None = None, reads: int | None = None):
        self.remote = remote.rstrip("/")
        self.config = config
        self.env = {k: v for k, v in os.environ.items() if k not in ("RCLONE_USER", "RCLONE_PASS")}
        if config:
            self.env["RCLONE_CONFIG"] = str(config)
        self.backend = _backend_type(self.remote, config)
        self.gate = pool.Gate(reads or pool.default_reads(self.backend))
        self._serve: pool.ServeHttp | None = None
        self._serve_lock = threading.Lock()
        self._warned = 0.0

    def describe(self) -> str:
        return f"connected storage {self.remote}"

    def _run(self, *args, binary=False):
        r = subprocess.run(["rclone", *args], capture_output=True, env=self.env, timeout=3600)
        if r.returncode:
            from ..connect import conf_secrets, friendly, scrub          # shown in the web app: no secrets in it
            err = r.stderr.decode(errors="replace").strip()
            err = scrub(err, conf_secrets(self.config) if self.config else ())
            what = "list the photos" if args[0] == "lsjson" else "read a photo"
            raise RuntimeError(f"couldn't {what}: {friendly(err.splitlines()[-1] if err else '')[:500]}")
        return r.stdout if binary else r.stdout.decode()

    def set_limit(self, reads: int | None):
        """Photos read at once (None: the default for this kind of source). rclone's own connection cap follows."""
        n = reads or pool.default_reads(self.backend)
        if n != self.gate.limit:
            self.gate.set_limit(n)
            if self._serve is not None:
                self._serve.limit = n
                self._serve.stop(final=False)     # started again with the new cap at the next read

    def list(self) -> list[Entry]:
        # one connection, and one of the source's read slots: a poll never adds sessions on top of the limit
        with self.gate.slot(pool.DETECT):
            items = json.loads(self._run("lsjson", "-R", "--files-only", "--no-mimetype", "--no-modtime",
                                         *pool.ONE_SESSION, self.remote) or "[]")
        return _filter([Entry(i["Path"], int(i["Size"])) for i in items])

    def top(self) -> set[str]:
        """The top folders (top_keys): one listing of the top level, inside one of the source's read slots."""
        with self.gate.slot(pool.INTERACTIVE):
            items = json.loads(self._run("lsjson", "--max-depth", "1", "--no-mimetype", "--no-modtime",
                                         *pool.ONE_SESSION, self.remote) or "[]")
        return top_keys((i.get("Name", ""), bool(i.get("IsDir"))) for i in items)

    def sample(self, max_files: int = SAMPLE_FILES, max_depth: int = SAMPLE_DEPTH,
               seconds: float = SAMPLE_SECONDS) -> tuple[list[Entry], bool]:
        """A quick listing for the folder picker's preview: rclone's listing is read as it comes (one file a line)
        and stopped after max_files files or `seconds`. Returns (entries, cut short)."""
        errf = tempfile.TemporaryFile()        # a file, not a pipe: a chatty stderr can't block the listing
        p = subprocess.Popen(["rclone", "lsjson", "-R", "--files-only", "--no-mimetype", "--no-modtime",
                              *pool.ONE_SESSION, "--max-depth", str(max_depth), self.remote], stdout=subprocess.PIPE,
                             stderr=errf, env=self.env)
        stopped = threading.Event()

        def stop():
            stopped.set()
            p.kill()
        timer = threading.Timer(seconds, stop)
        timer.start()
        out = []
        try:
            for line in p.stdout:
                line = line.strip().rstrip(b",")
                if not line.startswith(b"{"):
                    continue
                try:
                    i = json.loads(line)
                    out.append(Entry(i["Path"], int(i["Size"])))
                except (ValueError, KeyError, TypeError):
                    continue
                if len(out) >= max_files:
                    stop()
                    break
            p.wait()
        finally:
            timer.cancel()
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
            errf.seek(0)
            err = errf.read()
            errf.close()
        if p.returncode and not stopped.is_set():
            from ..connect import conf_secrets, friendly, scrub
            e = scrub(err.decode(errors="replace").strip(), conf_secrets(self.config) if self.config else ())
            raise RuntimeError(f"couldn't list the photos: {friendly(e.splitlines()[-1] if e else '')[:500]}")
        return _filter(out), stopped.is_set()

    def _scrub(self, text: str) -> str:
        from ..connect import conf_secrets, scrub
        return scrub(text, conf_secrets(self.config) if self.config else ())

    def read(self, path: str) -> bytes:
        """One photo, through the shared connection (pool.py), at most gate.limit at once. A photo the shared
        connection can't answer (newer than its folder listing, or it couldn't start) is read with rclone cat."""
        if path.startswith("/") or any(x in ("", ".", "..") for x in path.split("/")):
            raise ValueError(f"path outside the source: {path}")     # as LocalSource: only paths inside its folder
        with self.gate.slot():
            if self.shared:
                if self._serve is None:
                    with self._serve_lock:
                        if self._serve is None:
                            self._serve = pool.ServeHttp(self.remote, self.env, scrub=self._scrub,
                                                         limit=self.gate.limit)
                try:
                    return self._serve.get(path)
                except FileNotFoundError:
                    pass                          # maybe newer than rclone's folder listing: rclone cat checks
                except pool.NotServing as e:
                    now = time.monotonic()
                    if now - self._warned > 600:
                        self._warned = now
                        log.warning("photo source: the shared connection couldn't read a photo (%s): reading "
                                    "photos one at a time instead", self._scrub(str(e)))
            return self._run("cat", *pool.ONE_SESSION, f"{self.remote}/{path}", binary=True)

    def close(self):
        """Stop the shared connection (the photo source changed, or the server stops)."""
        if self._serve is not None:
            self._serve.stop()


def _backend_type(remote: str, config: Path | None) -> str:
    """The kind of an rclone remote ('sftp', 's3'...) from rclone.conf; 'local' for a plain path."""
    name, sep, _ = remote.partition(":")
    if not sep or "/" in name:
        return "local"
    if name.startswith(":"):
        return name[1:]
    if config is None or not Path(config).is_file():
        return ""
    import configparser
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    try:
        cp.read(config)
        return cp.get(name, "type", fallback="").strip().lower()
    except configparser.Error:
        return ""


def open_source(spec: str, data_dir: Path, reads: int | None = None):
    kind, _, rest = spec.partition(":")
    if kind == "local":
        return LocalSource(rest)
    if kind == "rclone":
        return RcloneSource(rest, data_dir / "rclone" / "rclone.conf", reads=reads)
    raise ValueError(f"PHOTO_SOURCE must start with local: or rclone: (got {spec!r})")
