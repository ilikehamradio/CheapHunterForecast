"""Upload photos from the web app or the CheapHunter app: the owner picks photos and the camera they came from.

Owner only: every route needs the admin token, and a share key never gets near them (access.SHARE_ROUTES doesn't list
them, so api.share_gate refuses a share key before the route runs; the routes' own admin guard is a second layer).

Where the photos go is the photo source itself, so they're read and checked like every other photo:

- the photo source is this server's photo library (Settings → Photos → Storage: the USB drive, or the server's
  own disk): photos are written there, with the same verified copy as SD cards and the SFTP inbox (imports.py);
- the photo source is connected storage that can be written (your own server or NAS over SFTP or SMB, WebDAV,
  Nextcloud, S3, B2): photos are written there with their own `rclone copyto` per photo, through the source's
  connection or another connection the owner picks to save with. Never through the read-only `rclone serve http`
  the server reads photos with (sources/pool.py);
- nothing set up to hold photos yet (the photo source is an empty or missing folder): the photo library on this
  server, which becomes the photo source;
- anything else (a folder mounted read-only, a read-only Google Drive or OneDrive sign-in, a shared link): uploads
  are refused with a plain reason. Photos are never put somewhere else instead.

Before the first write to a storage (an upload, or tidy.py moving loose photos), the owner must accept WRITE_WARNING (versioned, like the share-photos warning
in access.py): the server refuses to write until that storage's acceptance of this version is recorded
(write_acks). Uploads never overwrite or delete anything: a name that's taken gets a new one (IMG_0001~2.JPG), and a
photo that's already there (the same content, uploaded or read from any storage before, or the same name and size
in that camera) is skipped: "Already there."

Each photo is checked by its content (a JPEG, the kind the server reads), limited in size, given a safe name, kept
byte for byte (its EXIF date becomes the photo's time, as for every other photo) and queued for the detector at once.
A batch is one import record (source "upload", imports.py), so its progress shows like an SD card's.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from . import connect, db, extract, imports, pipeline, sharelink, storage
from .imports import Import, Tracker
from .sources import DATE_DIR, camera_of, spec_parts

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 64 * 1000 * 1000        # one photo; trail-camera photos are a few MB
MAX_FILES = 5000                        # photos in one batch...
MAX_BATCH_BYTES = 50 * 1000 ** 3        # ...and their size together
IDLE_CLOSE = 30 * 60                    # a batch nobody sent a photo to for this long is closed
CHUNK = 256 * 1024
TYPES = ("image/jpeg",)                 # what the server reads (sources.wanted): JPEG photos
WRITABLE_TYPES = {"sftp", "smb", "webdav", "s3", "b2"}   # connection kinds that can be given write access
MAX_NAME = 100

# Accepted once per storage, before the server first writes to it: an upload, or moving loose photos at the top into
# a folder (tidy.py). The web app and the CheapHunter app show it word for word. Bump the version when a point changes
# in substance: every storage must be accepted again. (2: moving loose photos, which deletes each original after
# its copy is checked.) Deleting copies (copies.py) isn't in it: that asks by itself, every time, right before it
# deletes, so a new version here never stops the uploads of an owner who doesn't delete anything.
WRITE_WARNING_VERSION = 2
WRITE_WARNING = {
    "version": WRITE_WARNING_VERSION,
    "title": "Read this first: the server will write to your storage",
    "points": [
        "Uploading photos, and moving loose photos into a folder when you ask for it, write to your storage "
        "({where}). Until now the server only read from it.",
        "Moving photos (and trail-cam videos) copies each one, checks the copy, then deletes the original. So the "
        "login needs to be able to delete there. Uploads only add files.",
        "Giving the server write access means a bug, a wrong setting or a server someone broke into could change "
        "or delete files there. The server is built never to overwrite anything, and to delete only a photo it has "
        "just copied and checked, but software can fail.",
        "Keep your own backup of everything in this storage, and check it now and then.",
        "Use a login that can read, write and delete only in this folder, share or bucket, never your main "
        "account. If you're unsure, give the server a separate folder or bucket of its own, and make a backup "
        "first.",
        "You alone are responsible for your storage, your files and your backups.",
        "CheapHunter Forecast is provided as is, with NO WARRANTY, under the GPL-3.0-or-later license (sections 15 "
        "and 16: no warranty, no liability). Its authors aren't responsible for lost, changed or damaged files.",
    ],
    "accept": "I've read this. I have a backup, and I'm responsible for my storage and files.",
}
# the short reminder next to the storage picker whenever a storage the server could write to is chosen
WRITE_REMINDER = ("Uploads write to this storage. Keep your own backup, and use a separate folder or share for "
                  "the server if you're unsure. You'll be asked to accept a warning before the first upload.")

# why uploads can't be saved, in plain words (shown as is in the web app and the CheapHunter app)
USE_STORAGE = ("To upload, keep photos on this server instead: Settings → Photos → Keep photos on this server → "
               "Storage → Read photos from here.")
READ_ONLY_FOLDER = ("Your photo storage is a folder this server can only read, so uploads can't be saved there. "
                    "Copy the photos into that folder yourself. " + USE_STORAGE)
READ_ONLY_SIGNIN = ("Your photo storage ({label}) is connected read-only, so uploads can't be saved there. Copy the "
                    "photos into it yourself. " + USE_STORAGE)
READ_ONLY_LINK = ("Your photo storage is a shared link, which is read-only, so uploads can't be saved there. Copy "
                  "the photos into the shared folder yourself. " + USE_STORAGE)
READ_ONLY_WRITE = ("Your photo storage is read-only, so uploads can't be saved there: its login isn't allowed to "
                   "write. Give that login write access to the photo folder, or pick a connection that can write "
                   "(Upload photos → Save with). Photos already uploaded are kept.")
# The Upload photos dialog's plain words when the photo storage can only be read, with its one-tap way out: "Keep
# uploads on this server" (POST /web/api/admin/storage/use-library, the same as Settings → Photos → Keep photos on this
# server → Storage → Read photos from here). The photos where they are now stay where they are and are still read.
NEEDS_OWN_PLACE = "To add photos from this computer, the server needs its own place to keep them."
PLAIN_FOLDER = "Your photos live in a folder this server can only read. " + NEEDS_OWN_PLACE
PLAIN_SIGNIN = "Your photos live in {label}, which this server can only read. " + NEEDS_OWN_PLACE
PLAIN_LINK = "Your photos come from a shared link, which this server can only read. " + NEEDS_OWN_PLACE
USE_LIBRARY_BUTTON = "Keep uploads on this server"
NOT_THERE = ("Your photo storage can't be used right now ({why}), so uploads can't be saved there. Fix it under "
             "Settings → Photos → Photo source first.")
NEEDS_ACK = ("Before the server first writes to this storage, read and accept the warning about it "
             f"(version {WRITE_WARNING_VERSION}).")
NO_DATE = ("The photo has no date in it, so the server can't tell when it was taken. It wasn't saved. Photos that were "
           "edited or sent in a message often lose their date: pick the one from the camera's card.")
FULL = "The storage is full. Photos uploaded so far are kept; free up space and try again."

RESULTS = ("added", "already", "not_photo", "too_big", "failed")


def utcnow() -> str:
    return imports.utcnow()


@dataclass
class Target:
    """Where uploads go now. key: the storage, for its warning acceptance and the photos already uploaded to it."""
    kind: str | None                    # library | remote | None (can't upload: problem says why)
    key: str | None = None
    where: str = ""
    problem: str | None = None
    remote: str | None = None           # rclone "name:folder" to write with (kind remote)
    library: Path | None = None         # kind library
    becomes_source: bool = False        # nothing held photos yet: the library becomes the photo source
    connection: str | None = None       # the connection it writes with (kind remote)
    source_connection: str | None = None
    plain: str | None = None            # can't upload because the storage is read-only: the plain words, and the
    #                                     way out is to keep uploads on this server (out()["fix"])

    def out(self) -> dict:
        fix = {"kind": "use_library", "message": self.plain, "button": USE_LIBRARY_BUTTON} if self.plain else None
        return {"ok": self.kind is not None, "kind": self.kind, "key": self.key, "where": self.where,
                "problem": self.problem, "becomes_source": self.becomes_source, "connection": self.connection,
                "source_connection": self.source_connection, "fix": fix}


def _empty_dir(p: Path) -> bool:
    try:
        return not p.is_dir() or not any(p.iterdir())
    except OSError:
        return True


def _library_where(s) -> str:
    try:
        m = storage.Drive(s).mount()
    except Exception:
        m = None
    return "the USB drive on this server" if m is not None else "this server's own disk"


def writable(name: str, opts: dict | None) -> str | None:
    """None if this connection could be given write access; else why not, in plain words."""
    if opts is None:
        return NOT_THERE.format(why="its connection was removed")
    typ = (opts.get("type") or "").strip().lower()
    if sharelink.is_link_remote(name):
        return READ_ONLY_LINK
    if typ in connect.OAUTH:
        return READ_ONLY_SIGNIN.format(label=connect.type_label(typ, opts))
    p = connect.problem(name, opts)
    if p is not None and typ not in TEST_TYPES:
        return NOT_THERE.format(why=p["message"].rstrip("."))
    if typ not in WRITABLE_TYPES | TEST_TYPES:
        return READ_ONLY_FOLDER
    return None


TEST_TYPES: set[str] = set()        # tests add "local" here, to write with a real rclone into a folder


def _plain(why: str, name: str, s) -> str | None:
    """The plain words for a storage that can only be read (Keep uploads on this server is the way out); None for
    anything else (a storage that's down, a login that isn't allowed to write: those are fixed where they are)."""
    if why == READ_ONLY_FOLDER:
        return PLAIN_FOLDER
    if why == READ_ONLY_LINK:
        return PLAIN_LINK
    opts = connect.conf_section(s.data_dir, name) or {}
    typ = (opts.get("type") or "").strip().lower()
    if typ in connect.OAUTH and why == READ_ONLY_SIGNIN.format(label=connect.type_label(typ, opts)):
        return PLAIN_SIGNIN.format(label=connect.type_label(typ, opts))
    return None


def _rclone_parts(spec: str) -> tuple[str, str]:
    """(connection, folder) of an "rclone:name:folder" photo source, the folder exactly as the source reads it."""
    name, _, folder = spec[len("rclone:"):].partition(":")
    return name, folder.rstrip("/") if folder.strip("/") else folder.strip("/")


def target(s, upload_connection: str | None = None, spec: str | None = None) -> Target:
    """Where an upload would be saved right now (nothing is written): on the default storage (the photo source
    setting), or on the storage spec when given (Upload photos → Save to)."""
    lib = storage.library_dir(s)
    spec = (s.source if spec is None else spec) or ""
    parts = spec_parts(spec)
    if spec == storage.library_source(s) or (parts and parts[0] == "local" and Path(parts[1]) == lib):
        return Target("library", "library", "the photo library on " + _library_where(s), library=lib)
    if parts and parts[0] == "local":
        if _empty_dir(Path(parts[1])):
            return Target("library", "library", "the photo library on " + _library_where(s), library=lib,
                          becomes_source=True)
        return Target(None, where=connect.source_text(spec, s.data_dir), problem=READ_ONLY_FOLDER, plain=PLAIN_FOLDER)
    if parts and parts[0].startswith("rclone:"):
        src_name, folder = _rclone_parts(spec)
        name = upload_connection or src_name
        why = writable(src_name, connect.conf_section(s.data_dir, src_name)) if name == src_name else None
        if why is None:
            why = writable(name, connect.conf_section(s.data_dir, name))
        where = connect.source_text(f"rclone:{name}:{folder}", s.data_dir)
        if why:
            return Target(None, where=where, problem=why, connection=name, source_connection=src_name,
                          plain=_plain(why, name, s))
        return Target("remote", f"rclone:{name}:{folder}", where, remote=f"{name}:{folder}", connection=name,
                      source_connection=src_name)
    return Target(None, problem=NOT_THERE.format(why="no photo source is set"))


# --------------------------------------------------------------------------- the warning, per storage
def ack(con, key: str) -> dict | None:
    r = con.execute("SELECT version, accepted_at FROM write_acks WHERE target = ?", (key,)).fetchone()
    return None if r is None else {"version": r[0], "accepted_at": r[1]}


def ack_ok(con, key: str | None) -> bool:
    a = ack(con, key) if key else None
    return bool(a and a["version"] == WRITE_WARNING_VERSION and a["accepted_at"])


def accepted(body) -> bool:
    return isinstance(body, dict) and body.get("accept") is True and body.get("version") == WRITE_WARNING_VERSION


def record_ack(con, key: str, now: str) -> None:
    con.execute("INSERT INTO write_acks (target, version, accepted_at) VALUES (?, ?, ?) ON CONFLICT (target) DO "
                "UPDATE SET version = excluded.version, accepted_at = excluded.accepted_at",
                (key, WRITE_WARNING_VERSION, now))


# The same warning, short, for the photo library on this server's own disk (the server made it, no login is
# involved): the full text stays with it, folded under Details, and the same checkbox is accepted.
SHORT_LIBRARY = {
    "title": "Photos are saved on this server",
    "points": [
        "Uploaded photos are saved in {where}, in a folder for each camera. Nothing there is ever overwritten.",
        "Moving loose photos into a folder copies each one, checks the copy, then deletes the original.",
        "Keep the SD card, or your own copy, until you've seen the photos here: software can fail.",
    ],
}


def warning_for(where: str, kind: str | None = None) -> dict:
    w = json.loads(json.dumps(WRITE_WARNING))
    w["points"] = [p.format(where=where or "your storage") for p in w["points"]]
    if kind == "library":
        w["short"] = {"title": SHORT_LIBRARY["title"],
                      "points": [p.format(where=where or "this server") for p in SHORT_LIBRARY["points"]]}
    return w


# --------------------------------------------------------------------------- names and content
def safe_name(name: str | None) -> str:
    """A plain file name for an uploaded photo: no folders, no hidden or odd characters, ending in .jpg/.jpeg."""
    base = re.split(r"[/\\]", str(name or ""))[-1]
    base = "".join(c for c in unicodedata.normalize("NFKD", base) if not unicodedata.combining(c))
    base = "".join(c if (c.isascii() and (c.isalnum() or c in " ._-()+")) else "_" for c in base)
    base = re.sub(r"\s+", " ", base)
    base = re.sub(r"\.{2,}", ".", base).strip(" .").lstrip("._-")
    stem, ext = os.path.splitext(base)
    if ext.lower() not in (".jpg", ".jpeg"):
        ext = ".jpg"                      # the content is a JPEG (checked): the server reads it by this ending
    stem = stem[:MAX_NAME - 5].rstrip(" .") or "photo"
    return stem + ext


JPEG_END_WINDOW = 64 * 1024              # a JPEG's end marker is looked for in this much of its end


def jpeg_ends(path: Path) -> bool:
    """The JPEG's end marker (FF D9) is near its end: a photo cut short has none there. FF D9 can't occur inside
    the image data (an FF there is always followed by 00 or a restart marker), and the window leaves room for
    the few bytes of padding or a small trailer some cameras write after it."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            n = f.tell()
            f.seek(max(0, n - JPEG_END_WINDOW))
            return b"\xff\xd9" in f.read()
    except OSError:
        return False


def is_jpeg(path: Path) -> bool:
    """By content, never by name: a JPEG's start marker, and Pillow agreeing it's a JPEG image."""
    try:
        with open(path, "rb") as f:
            if f.read(3) != b"\xff\xd8\xff":
                return False
        from PIL import Image
        with Image.open(path) as im:
            return im.format == "JPEG" and im.width > 0 and im.height > 0
    except Exception:
        return False


def check_camera(name: str) -> str:
    """A NEW camera's name: a safe folder name, never a date, never the top of a storage's key (RESERVED)."""
    cam = imports.clean_camera(name)
    if DATE_DIR.match(cam):
        raise ValueError("a camera name can't look like a date (that's how dated folders are read)")
    if cam.casefold() in RESERVED:
        raise ValueError(f"'{cam}' is a reserved name (the server uses it for the top of a storage): pick another")
    return cam


# the top of a storage's internal key (sources.camera_of of a photo at the top), and "main", what it was called
RESERVED = {"main", camera_of("IMG_0001.JPG").casefold()}
EXISTING_OK = re.compile(r"^[^/\\\x00-\x1f]{1,255}$")     # one folder name: no folders inside it, no control characters


def _same_name(name: str) -> str:
    """For comparing camera names: case, spaces and underscores aside ('North Feeder' is north_feeder)."""
    return re.sub(r"[\s_]+", " ", str(name)).strip().casefold()


def resolve_camera(con, name: str) -> str:
    """The camera an upload goes to. A camera the server has, by its id (any folder name read from a storage, like
    'Ridge Cam (2)': the folder is there already), else one whose id or name is the same as the name asked for
    (case, spaces and underscores aside), so no second camera with the same name is made; else a new camera, whose
    name must pass check_camera. Raises ValueError."""
    name = str(name or "")
    row = con.execute("SELECT camera FROM cameras WHERE camera = ?", (name,)).fetchone()
    if row is None and name.strip():
        want = _same_name(name)
        hits = sorted((_same_name(c) != want, c) for c, n in con.execute("SELECT camera, name FROM cameras")
                      if want in (_same_name(c), _same_name(n or "")))
        row = (hits[0][1],) if hits else None          # its id first, then its name
    if row is None:
        return check_camera(name)
    cam = row[0]
    if not EXISTING_OK.match(cam) or cam.strip() in (".", ".."):
        raise ValueError("this camera's folder name can't be used for uploads")
    return cam


def _free(names: dict[str, int], name: str) -> str:
    if name not in names:
        return name
    p = PurePosixPath(name)
    for i in range(2, 10_000):
        c = f"{p.stem}~{i}{p.suffix}"
        if c not in names:
            return c
    raise imports.ImportError_("too many files with the same name")


def write_problem(text: str) -> str | None:
    """What a storage's "no" means: 'read_only' (not allowed), 'full', or None (something else)."""
    text = text.lower()
    if any(w in text for w in ("permission denied", "access denied", "read-only", "read only", "forbidden",
                               "403", "not allowed", "accessdenied", "status_access_denied", "unauthorized")):
        return "read_only"
    if any(w in text for w in ("no space", "quota", "insufficient storage", "507")):
        return "full"
    return None


class WriteError(Exception):
    """rclone couldn't do it (the scrubbed line, for the log and for sorting out what went wrong)."""


class Refused(Exception):
    """The upload can't go on (status for the API, plain words for the owner)."""

    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


# --------------------------------------------------------------------------- batches
@dataclass
class Batch:
    imp: Import
    target: Target
    tracker: Tracker
    last: float = field(default_factory=time.monotonic)
    listings: dict[str, dict[str, int]] = field(default_factory=dict)   # remote folder -> {name: size}
    lock: threading.Lock = field(default_factory=threading.Lock)
    names: set[str] = field(default_factory=set)
    sid: int = 1                         # the storage the photos go to (and are queued for)


class Uploads:
    """The open batches, on top of the import hub (imports.Hub, source "upload")."""

    def __init__(self, service):
        self.service = service
        self.hub = service.hub
        self._lock = threading.Lock()
        self._batches: dict[str, Batch] = {}
        self.hub.cancel_handlers["upload"] = self._cancel
        self.rclone = None

    @property
    def s(self):
        return self.service.settings

    def connection(self) -> str | None:
        r = self.service.reader().execute("SELECT value FROM meta WHERE key = 'upload_connection'").fetchone()
        return r[0] if r and r[0] else None

    def target(self, sid: int | None = None) -> Target:
        """Where uploads go: the default storage, or storage sid (Upload photos → Save to)."""
        st = self.service.storages
        if sid is None or sid == st.default:
            return target(self.s, self.connection())
        if sid not in st.srcs:
            return Target(None, problem=NOT_THERE.format(why="that storage isn't read now"))
        return target(self.s, None, spec=st.spec(sid))

    def storage_of(self, t: Target, sid: int | None) -> int:
        """The storage a target is on (its photos are queued there)."""
        return self.service.storages.default if sid is None else sid

    def choices(self) -> dict:
        """Upload photos → Save to: the storages uploads could go to, and for each camera the one most of its photos
        are on (the picker's choice for it, when that one can take uploads; the default storage otherwise)."""
        svc = self.service
        out = []
        for st in svc.storage_status():
            if st["enabled"]:
                t = self.target(st["id"])
                out.append({"id": st["id"], "short": st["short"], "where": st["where"], "name": st["name"],
                            "default": st["default"], "ok": t.kind is not None, "problem": t.problem})
        ok = {x["id"] for x in out if x["ok"]}
        cams: dict[str, int] = {}
        for cam, sid, n in svc.reader().execute("SELECT camera, source_id, count(*) FROM photos WHERE camera IS NOT "
                                                "NULL GROUP BY camera, source_id ORDER BY count(*) DESC, source_id"):
            if sid in ok and cam not in cams:
                cams[cam] = sid
        return {"storages": out, "camera_storage": cams, "default": svc.storages.default}

    def tmp_dir(self) -> Path:
        d = Path(self.s.data_dir) / "upload-tmp"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _rc(self):
        if self.rclone is None:
            self.rclone = connect.Rclone(Path(self.s.data_dir))
        return self.rclone

    def _run(self, *args, timeout=300) -> str:
        """rclone's output; a failure raises WriteError with its last line, scrubbed of secrets (classified by
        _remote_error, logged, never shown as is)."""
        rc = self._rc()
        try:
            r = subprocess.run(["rclone", *args], capture_output=True, env=rc.env(), timeout=timeout,
                               executable=str(rc.bin_dir / "rclone"))
        except subprocess.TimeoutExpired:
            raise WriteError("timed out")
        rc.secure()
        if r.returncode:
            err = (r.stderr.decode(errors="replace").strip().splitlines() or ["rclone failed"])[-1]
            raise WriteError(connect.scrub(err, connect.conf_secrets(rc.conf))[:400])
        return r.stdout.decode(errors="replace")

    # ----------------------------------------------------------- saving with another connection
    def set_connection(self, name: str | None) -> Target:
        name = (name or "").strip() or None
        spec = self.s.source or ""
        parts = spec_parts(spec)
        if name is not None:
            if not (parts and parts[0].startswith("rclone:")):
                raise Refused(409, "Saving with another connection is only for a photo source on connected storage.")
            src, folder = _rclone_parts(spec)
            if name == src:
                name = None
            else:
                why = writable(name, connect.conf_section(self.s.data_dir, name))
                if why:
                    raise Refused(409, why)
                # it must reach the same folder: the same folders at the top as the photo source's connection
                try:
                    mine = self._run("lsf", "--dirs-only", *connect.NET_FLAGS, f"{name}:{folder}", timeout=120)
                    theirs = self._run("lsf", "--dirs-only", *connect.NET_FLAGS, f"{src}:{folder}", timeout=120)
                except WriteError as e:
                    raise Refused(409, "Couldn't look into that folder with this connection: "
                                  + connect.friendly(str(e)))
                if sorted(mine.split()) != sorted(theirs.split()):
                    raise Refused(409, "That connection doesn't show the same folders as your photo source. Pick a "
                                       "connection that reaches the same folder (folder: "
                                       f"{folder or 'the top folder'}).")
        with self.service.writer() as con:
            if name is None:
                con.execute("DELETE FROM meta WHERE key = 'upload_connection'")
            else:
                con.execute("INSERT INTO meta VALUES ('upload_connection', ?) ON CONFLICT(key) DO UPDATE SET "
                            "value = excluded.value", (name,))
        return self.target()

    def connections(self) -> list[dict]:
        """Connections that could save uploads: label and detail only, never a secret."""
        try:
            rem = self._rc().remotes() if (Path(self.s.data_dir) / "rclone" / "rclone.conf").exists() else []
        except connect.ConnectError:
            return []
        out = []
        for r in rem:
            opts = connect.conf_section(self.s.data_dir, r["name"])
            if writable(r["name"], opts) is None:
                out.append({"name": r["name"], "label": r.get("label") or r.get("type"), "detail": r.get("detail", "")})
        return out

    # ----------------------------------------------------------- a batch
    def begin(self, camera: str, files: int, total_bytes: int, warning: dict | None = None,
              sid: int | None = None) -> Import:
        self.sweep()
        try:
            cam = resolve_camera(self.service.reader(), camera)
        except ValueError as e:
            raise Refused(422, str(e))
        if files < 1 or files > MAX_FILES:
            raise Refused(422, f"Upload 1 to {MAX_FILES} photos at a time.")
        if total_bytes < 0 or total_bytes > MAX_BATCH_BYTES:
            raise Refused(422, f"Upload at most {MAX_BATCH_BYTES // 1000 ** 3} GB at a time.")
        t = self.target(sid)
        if t.kind is None:
            raise Refused(409, t.problem or "Uploads can't be saved anywhere right now.", problem=True)
        with self.service.writer() as con:
            if not ack_ok(con, t.key):
                if not accepted(warning):
                    raise Refused(409, NEEDS_ACK, needs_ack=True, warning=warning_for(t.where, t.kind), key=t.key)
                record_ack(con, t.key, utcnow())
        if t.kind == "library":
            try:
                storage.ensure_dirs(self.s)
            except OSError as e:
                raise Refused(507 if e.errno == 28 else 500, imports.plain_os_error(e, source="sftp"))
            free = imports.free_bytes(t.library)
            if free is not None and free - total_bytes < imports.RESERVE:
                raise Refused(507, FULL)
            if t.becomes_source:
                self.service.update_settings({"source": storage.library_source(self.s)})
                t, sid = self.target(), None
        imp = Import(id="upl_" + secrets.token_hex(6), source="upload", camera=cam, files_total=files,
                     bytes_total=total_bytes, card_label=t.where)
        b = Batch(imp, t, Tracker(imp, self.hub.update), sid=self.storage_of(t, sid))
        with self._lock:
            self._batches[imp.id] = b
        b.tracker.state("copying")
        log.info("upload %s: %d photos for camera %s", imp.id, files, cam)
        return imp

    def get(self, imp_id: str) -> Batch:
        with self._lock:
            b = self._batches.get(imp_id)
        if b is None:
            imp = self.hub.get(imp_id)
            if imp is None or imp.source != "upload":
                raise Refused(404, "no such upload")
            raise Refused(409, "This upload has finished. Start a new one to send more photos.", finished=True)
        return b

    def receive(self, imp_id: str, name: str, length: int | None) -> tuple[Batch, Path]:
        """Checks before the body is read; returns the batch and a fresh temporary file to stream into."""
        b = self.get(imp_id)
        if length is not None and length > MAX_FILE_BYTES:
            raise Refused(413, f"That photo is bigger than {MAX_FILE_BYTES // 1_000_000} MB.", result="too_big")
        b.last = time.monotonic()
        return b, self.tmp_dir() / f".up-{secrets.token_hex(8)}.part"

    def store(self, b: Batch, tmp: Path, name: str, size: int, sha: str) -> dict:
        """The photo, fully received into tmp: check it and save it. tmp is removed whatever happens."""
        try:
            with b.lock:
                return self._store(b, tmp, name, size, sha)
        finally:
            tmp.unlink(missing_ok=True)
            b.last = time.monotonic()

    def _count(self, b: Batch, result: str, size: int, error: str | None = None):
        imp = b.imp
        if result == "added":
            imp.files_done += 1
        elif result == "already":
            imp.files_skipped += 1
        else:
            imp.files_failed += 1
        imp.bytes_done += size
        if error:
            imp.error = error
        b.tracker.tick(force=True)

    def _store(self, b: Batch, tmp: Path, name: str, size: int, sha: str) -> dict:
        imp, t, cam = b.imp, b.target, b.imp.camera
        clean = safe_name(name)
        out = {"name": str(name or "")[:200], "saved_as": None}
        if b.imp.state not in imports.ACTIVE:
            raise Refused(409, "This upload has finished. Start a new one to send more photos.", finished=True)
        if size > MAX_FILE_BYTES:
            self._count(b, "too_big", size)
            return {**out, "result": "too_big", "message": f"Bigger than {MAX_FILE_BYTES // 1_000_000} MB."}
        if size == 0 or not is_jpeg(tmp):
            self._count(b, "not_photo", size)
            return {**out, "result": "not_photo",
                    "message": "Not a photo the server can read (it reads JPEG photos, the kind trail cameras save)."}
        if not jpeg_ends(tmp):
            self._count(b, "failed", size)
            return {**out, "result": "failed",
                    "message": "The photo is cut short (its end is missing), so it wasn't saved. Copy it off the "
                               "card again and send it again."}
        if not extract.has_time(tmp, clean):
            self._count(b, "failed", size, f"{clean}: {NO_DATE}")
            return {**out, "result": "failed", "reason": "no_date", "message": NO_DATE}
        con = self.service.reader()
        if con.execute("SELECT 1 FROM uploaded_files WHERE target = ? AND sha256 = ?", (t.key, sha)).fetchone() \
                or self._same_name_and_size(con, cam, clean, size) \
                or pipeline.same_content(con, sha, 0):     # read from a storage already, under any name or camera
            self._count(b, "already", size)
            return {**out, "result": "already", "message": "Already there."}
        day = datetime.now().strftime("%Y-%m-%d")
        try:
            rel = self._save_library(b, tmp, clean, size, sha, day) if t.kind == "library" else \
                self._save_remote(b, tmp, clean, size, day)
        except Refused:
            raise
        except imports.ImportError_ as e:
            self._count(b, "failed", size, str(e))
            return {**out, "result": "failed", "message": str(e)}
        except OSError as e:
            msg = imports.plain_os_error(e, source="sftp")
            if e.errno == 28:
                self._fail(b, FULL)
                raise Refused(507, FULL)
            self._count(b, "failed", size, msg)
            return {**out, "result": "failed", "message": msg}
        if rel is None:
            self._count(b, "already", size)
            return {**out, "result": "already", "message": "Already there."}
        self._queue(t, rel, size, sha, cam, b.sid)
        self._count(b, "added", size)
        return {**out, "result": "added", "saved_as": PurePosixPath(rel).name, "message": "Added."}

    def have(self, imp_id: str, files: list[tuple[str, int]]) -> list[int]:
        """The indexes of the photos (name, size) this batch's camera has already: the same safe name and size, as
        _store would skip them. One query for the whole list, whatever its length."""
        b = self.get(imp_id)
        b.last = time.monotonic()
        # (one without a date, saved by an older version, is sent again: the answer then says what's wrong with it)
        rows = self.service.reader().execute("SELECT path, size FROM photos WHERE camera = ? AND NOT (status = 'error' "
                                             "AND COALESCE(error, '') LIKE '%no time in EXIF%')", (b.imp.camera,))
        there = {(PurePosixPath(p).name, n) for p, n in rows}
        out = [i for i, (name, size) in enumerate(files) if (safe_name(name), size) in there]
        if out:                              # counted as skipped, like a photo sent and found there
            with b.lock:
                b.imp.files_skipped += len(out)
                b.imp.bytes_done += sum(files[i][1] for i in out)
                b.tracker.tick(force=True)
        return out

    def _folder(self, cam: str, sid: int = 1) -> str:
        """The camera's top folder in the storage: the one given to it (Sync photos with storage, Folders &
        cameras), if any."""
        return pipeline.folder_for(self.service.reader(), cam, sid)

    def _same_name_and_size(self, con, cam: str, name: str, size: int) -> bool:
        for (path,) in con.execute("SELECT path FROM photos WHERE camera = ? AND size = ?", (cam, size)):
            if PurePosixPath(path).name == name:
                return True
        return False

    def _save_library(self, b: Batch, tmp: Path, name: str, size: int, sha: str, day: str) -> str | None:
        lib = b.target.library
        index = imports.Index(lib)
        try:
            if index.has(sha):
                return None
            top = self._folder(b.imp.camera, b.sid)
            final = imports.copy_verified(tmp, lib / top / day / name, size, index,
                                          f"{top}/{day}/{name}", "upload", threading.Event(), lambda n: None)
        finally:
            index.close()
        if not final:
            return None
        return Path(final).relative_to(lib).as_posix()

    def _save_remote(self, b: Batch, tmp: Path, name: str, size: int, day: str) -> str | None:
        folder = f"{self._folder(b.imp.camera, b.sid)}/{day}"
        conn, top = b.target.remote.split(":", 1)
        base = f"{conn}:{top.rstrip('/') + '/' if top.strip('/') else top}{folder}"
        names = b.listings.get(folder)
        if names is None:
            try:
                items = json.loads(self._run("lsjson", "--files-only", "--no-mimetype", "--no-modtime",
                                             *connect.NET_FLAGS, base) or "[]")
            except WriteError as e:
                if "directory not found" not in str(e).lower():
                    raise self._remote_error(b, e)
                items = []                       # the camera's folder for today isn't there yet
            names = b.listings[folder] = {i["Name"]: int(i["Size"]) for i in items}
        if names.get(name) == size:
            return None
        for _ in range(5):
            dest = _free(names, name)
            try:
                # --ignore-existing: a file already at that name (someone else's, since the listing) is never touched
                self._run("copyto", "--ignore-existing", *connect.NET_FLAGS, str(tmp), f"{base}/{dest}",
                          timeout=1800)
                st = json.loads(self._run("lsjson", "--stat", "--no-mimetype", "--no-modtime", *connect.NET_FLAGS,
                                          f"{base}/{dest}") or "{}")
            except WriteError as e:
                raise self._remote_error(b, e)
            got = int(st.get("Size", -1)) if isinstance(st, dict) else -1
            names[dest] = got
            if got == size:
                return f"{folder}/{dest}"
            # another file took that name meanwhile: it stays as it is, and this photo gets the next free name
        raise imports.ImportError_("Couldn't find a free name for this photo in its camera's folder.")

    def _remote_error(self, b: Batch, e: Exception) -> Exception:
        kind = write_problem(str(e))
        log.warning("upload %s: the storage said: %s", b.imp.id, str(e)[:300])
        if kind == "read_only":
            self._fail(b, READ_ONLY_WRITE)
            return Refused(409, READ_ONLY_WRITE, read_only=True)
        if kind == "full":
            self._fail(b, FULL)
            return Refused(507, FULL)
        return imports.ImportError_("Couldn't save this photo to your storage: " + connect.friendly(str(e)))

    def _fail(self, b: Batch, msg: str):
        with self._lock:
            self._batches.pop(b.imp.id, None)
        b.tracker.state("failed", error=msg)

    def _queue(self, t: Target, rel: str, size: int, sha: str, cam: str, sid: int = 1):
        """Into the detector's queue at once (ingest would find it at the next look, as the same path and size)."""
        s = self.s
        now = db.now_local(s.zone)
        with db.patient(), self.service.writer() as con:     # the photo is in the storage already
            read_as = pipeline.camera_for(rel, pipeline.folder_map(con, sid))
            if read_as != cam and cam != "main":
                log.warning("upload: %s isn't read as camera %s", rel, cam)
            pipeline.ensure_camera(con, read_as, s)
            con.execute("INSERT OR IGNORE INTO photos (source_id, path, size, status, camera, queued_at) VALUES "
                        "(?, ?, ?, 'queued', ?, ?)", (sid, rel, size, read_as, now))
            con.execute("INSERT OR IGNORE INTO uploaded_files (target, sha256, path, size, uploaded_at, source_id) "
                        "VALUES (?, ?, ?, ?, ?, ?)", (t.key, sha, rel, size, utcnow(), sid))
        self.service.wake()

    def finish(self, imp_id: str) -> Import:
        b = self.get(imp_id)
        with self._lock:
            self._batches.pop(imp_id, None)
        with b.lock:
            b.tracker.state("verifying")
            b.tracker.state("done")
        return b.imp

    def _cancel(self, imp_id: str):
        with self._lock:
            b = self._batches.pop(imp_id, None)
        if b is not None:
            b.tracker.state("cancelled")

    def sweep(self):
        """Close batches nobody has sent a photo to for IDLE_CLOSE (an app that lost its connection)."""
        now = time.monotonic()
        with self._lock:
            old = [b for b in self._batches.values() if now - b.last > IDLE_CLOSE]
            for b in old:
                self._batches.pop(b.imp.id, None)
        for b in old:
            b.tracker.state("done" if b.imp.files_done or b.imp.files_skipped else "cancelled")

    def limits(self) -> dict:
        return {"max_file_bytes": MAX_FILE_BYTES, "max_files": MAX_FILES, "max_batch_bytes": MAX_BATCH_BYTES,
                "types": list(TYPES)}
