"""The built-in SFTP inbox: copy photos from a phone or computer straight onto the server's drive.

Off by default; turned on in Settings → Photos & storage → SFTP inbox. One upload user (`upload`), with a generated password (only
its scrypt hash is kept) and/or pasted public keys. It is an SFTP server only (AsyncSSH, used under its
GPL-2.0-or-later option): no shell, no commands, no SCP, no port or agent forwarding, no links. The user is
locked into the inbox folder on the drive (storage.inbox_dir). "Upload only" (the default) may list folders,
make folders and upload new files, and tidy up only what it uploaded in the same session; "read and write" may
also read, rename and delete inside the inbox.

Failed logins are slowed down, counted per address (five in 15 minutes locks that address out for 15 minutes,
doubling each time, up to a day) and overall (30 a minute pauses all logins for a minute), and logged without the
password or the user name typed. By default only home-network (private) addresses may connect: the inbox is
for the home network and must not be port-forwarded. The host key is made once and kept in DATA_DIR/sftp, and its
fingerprint is shown in Settings so a client can check it.

Uploads in one connection form one import (source "sftp", imports.py): counts are updated as files arrive, and
when the connection closes the photos and videos are moved from the inbox into the photo library (same folder
names, so the top folder is the camera), skipping ones the library already has. Files left behind (a crash, a
connection that stays open) are swept in after they have sat untouched for a while.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import queue
import secrets
import threading
import time
from pathlib import Path, PurePosixPath

import asyncssh

from . import imports, storage
from .imports import Import, Tracker

log = logging.getLogger(__name__)
logging.getLogger("asyncssh").setLevel(logging.WARNING)

USER = "upload"
LISTEN_PORT = 2222
MODES = ("upload", "readwrite")
PW_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"       # no 0/o, 1/l/i: easy to read out and type on a phone
MAX_FAILS = 5                 # per address, within FAIL_WINDOW
FAIL_WINDOW = 15 * 60
LOCK_FIRST = 15 * 60
LOCK_MAX = 24 * 3600
GLOBAL_MAX = 30               # failed logins a minute, from anywhere, before all logins pause
GLOBAL_PAUSE = 60
FAIL_DELAY = 1.0
IDLE_SWEEP = 10 * 60          # inbox files untouched this long, and not in an open session, are sorted in
SWEEP_EVERY = 60
PARTIAL_SUFFIXES = (".filepart", ".part", ".partial", ".tmp", ".crdownload", ".chf-part")


# --------------------------------------------------------------------------- the login, kept in DATA_DIR/sftp
def _dir(data_dir: Path) -> Path:
    d = Path(data_dir) / "sftp"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def _write_private(p: Path, data: bytes) -> None:
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, p)


def _hash_pw(pw: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    n, r, p = 2 ** 14, 8, 1
    h = hashlib.scrypt(pw.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def _check_pw(pw: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, h = stored.split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(h))
    except (ValueError, TypeError):
        return False


def new_password() -> str:
    """About 98 bits: five groups of four, e.g. 'k7mq-2xrp-...'."""
    return "-".join("".join(secrets.choice(PW_ALPHABET) for _ in range(4)) for _ in range(5))


class Login:
    """The upload user's password hash and public keys (DATA_DIR/sftp/login.json, 0600). Never returned by the API."""

    def __init__(self, data_dir: Path):
        self.path = _dir(data_dir) / "login.json"
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, d: dict) -> None:
        _write_private(self.path, json.dumps(d).encode())

    def summary(self) -> dict:
        d = self._load()
        keys = d.get("keys") or []
        return {"user": USER if d.get("password") or keys else None, "has_password": bool(d.get("password")),
                "keys": [_key_text(k) for k in keys]}

    def set_password(self) -> str:
        pw = new_password()
        with self._lock:
            d = self._load()
            d["password"] = _hash_pw(pw)
            self._save(d)
        return pw

    def clear_password(self) -> None:
        with self._lock:
            d = self._load()
            d.pop("password", None)
            self._save(d)

    def add_key(self, text: str) -> str:
        text = " ".join((text or "").strip().split())
        if not text or len(text) > 16384 or "\n" in text:
            raise ValueError("paste one public key: a single line that starts with ssh-ed25519, ssh-rsa or ecdsa-")
        try:
            key = asyncssh.import_public_key(text)
        except (asyncssh.KeyImportError, ValueError):
            raise ValueError("that isn't a public key. Paste the .pub file's line, like “ssh-ed25519 AAAA… name”. "
                             "Never paste a private key.")
        key.set_comment(None)
        line = key.export_public_key("openssh").decode().strip()
        comment = text.split(" ", 2)[2] if len(text.split(" ", 2)) > 2 else ""
        line = (line + " " + comment[:60]).strip() if comment else line
        with self._lock:
            d = self._load()
            keys = [k for k in d.get("keys") or [] if k.split()[:2] != line.split()[:2]]
            d["keys"] = keys + [line]
            if len(d["keys"]) > 10:
                raise ValueError("ten keys is the limit: remove one first")
            self._save(d)
        return _key_text(line)

    def remove_key(self, fingerprint: str) -> bool:
        with self._lock:
            d = self._load()
            keys = d.get("keys") or []
            left = [k for k in keys if _key_text(k)["fingerprint"] != fingerprint]
            d["keys"] = left
            self._save(d)
            return len(left) != len(keys)

    def check_password(self, user: str, pw: str) -> bool:
        stored = self._load().get("password")
        ok_pw = _check_pw(pw, stored) if stored else _check_pw(pw, _DUMMY)   # same work either way
        return bool(stored) and ok_pw and hmac.compare_digest(user.encode(), USER.encode())

    def authorized_keys(self) -> str:
        return "\n".join(self._load().get("keys") or [])

    def has_password(self) -> bool:
        return bool(self._load().get("password"))


_DUMMY = _hash_pw("not-a-password", b"0" * 16)


def _key_text(line: str) -> dict:
    try:
        k = asyncssh.import_public_key(line)
        fp = k.get_fingerprint("sha256")
        alg = k.get_algorithm()
    except Exception:
        fp, alg = "?", "?"
    parts = line.split(" ", 2)
    return {"fingerprint": fp, "type": alg, "comment": parts[2] if len(parts) > 2 else ""}


def host_key(data_dir: Path):
    """The server's SSH host key (ed25519), made once and kept."""
    p = _dir(data_dir) / "ssh_host_ed25519_key"
    if p.exists():
        return asyncssh.read_private_key(str(p))
    k = asyncssh.generate_private_key("ssh-ed25519")
    _write_private(p, k.export_private_key())
    return k


def fingerprint(data_dir: Path) -> str:
    return host_key(data_dir).get_fingerprint("sha256")


# --------------------------------------------------------------------------- failed logins
class Lockout:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.fails: dict[str, list[float]] = {}
        self.locked: dict[str, tuple[float, float]] = {}   # ip -> (until, last lock length)
        self.recent: list[float] = []
        self.paused_until = 0.0
        self._lock = threading.Lock()

    def wait(self, ip: str) -> float:
        now = self.clock()
        with self._lock:
            until = max(self.locked.get(ip, (0, 0))[0], self.paused_until)
        return max(0.0, until - now)

    def fail(self, ip: str) -> bool:
        """Count a failed login; True if the address is now locked out."""
        now = self.clock()
        with self._lock:
            f = [t for t in self.fails.get(ip, []) if now - t < FAIL_WINDOW] + [now]
            self.fails[ip] = f
            self.recent = [t for t in self.recent if now - t < 60] + [now]
            if len(self.recent) >= GLOBAL_MAX and self.paused_until < now:
                self.paused_until = now + GLOBAL_PAUSE
                log.warning("sftp: %d failed logins in a minute: all logins paused for %d s", len(self.recent),
                            GLOBAL_PAUSE)
            if len(f) >= MAX_FAILS:
                last = self.locked.get(ip, (0, 0))[1]
                length = min(LOCK_MAX, last * 2 if last else LOCK_FIRST)
                self.locked[ip] = (now + length, length)
                self.fails[ip] = []
                return True
            return False

    def ok(self, ip: str) -> None:
        with self._lock:
            self.fails.pop(ip, None)


def home_address(ip: str | None) -> bool:
    """Private, loopback or link-local: the home network. Shared (CGNAT, Tailscale) and public addresses aren't."""
    try:
        a = ipaddress.ip_address((ip or "").split("%")[0])
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    if a in ipaddress.ip_network("100.64.0.0/10"):
        return False
    return a.is_private or a.is_loopback or a.is_link_local


# --------------------------------------------------------------------------- the SFTP side
class Session:
    """One connection's uploads."""

    def __init__(self, inbox: Inbox, peer: str):
        self.inbox, self.peer = inbox, peer
        self.created: set[str] = set()          # inbox-relative paths this session made
        self.uploaded: set[str] = set()
        self.tracker: Tracker | None = None
        self.open_files = 0

    def start_import(self):
        if self.tracker is None:
            imp = Import(id=imports.new_id(), source="sftp", state="copying", safe_to_remove=False)
            self.tracker = Tracker(imp, self.inbox.report)
            self.tracker.state("copying")


class InboxSFTP(asyncssh.SFTPServer):
    def __init__(self, chan, inbox: "Inbox"):
        self.inbox = inbox
        root = storage.inbox_dir(inbox.settings)
        root.mkdir(parents=True, exist_ok=True)
        super().__init__(chan, chroot=str(root))
        self._real_root = os.path.realpath(str(root)).encode()
        self.session = inbox.session_of(chan.get_connection())
        self.files: dict[int, tuple[str, bool]] = {}     # id(file) -> (relative path, writing)

    @property
    def upload_only(self) -> bool:
        return self.inbox.mode != "readwrite"

    # paths: inside the inbox, never through a link
    def map_path(self, path: bytes) -> bytes:
        local = super().map_path(path)
        real = os.path.realpath(local)
        if real != self._real_root and not real.startswith(self._real_root + b"/"):
            raise asyncssh.SFTPPermissionDenied("outside the inbox")
        return local

    def _rel(self, path: bytes) -> str:
        local = os.path.realpath(super().map_path(path))
        return os.fsdecode(local[len(self._real_root):]).lstrip("/")

    @staticmethod
    def _denied(why="not allowed in the upload inbox"):
        raise asyncssh.SFTPPermissionDenied(why)

    def open(self, path, pflags, attrs):
        rel = self._rel(path)
        if not rel or PurePosixPath(rel).name.startswith(".chf"):
            self._denied()
        local = self.map_path(path)
        writing = bool(pflags & (asyncssh.FXF_WRITE | asyncssh.FXF_APPEND | asyncssh.FXF_CREAT | asyncssh.FXF_TRUNC))
        if self.upload_only:
            if pflags & asyncssh.FXF_READ:
                self._denied("this inbox is upload-only: files can't be read back")
            if os.path.lexists(local) and rel not in self.session.created:
                self._denied("this inbox is upload-only: an existing file can't be replaced")
        new = writing and not os.path.lexists(local)
        f = super().open(path, pflags, attrs)       # a refused open starts no import
        self.files[id(f)] = (rel, writing)
        if writing:
            self.session.start_import()
            if new:
                self.session.created.add(rel)
            self.session.open_files += 1
        return f

    def open56(self, *a, **kw):
        raise asyncssh.SFTPOpUnsupported("use SFTP version 3")

    def write(self, file_obj, offset, data):
        n = super().write(file_obj, offset, data)
        if self.session.tracker is not None:
            self.session.tracker.bytes(len(data))
        return n

    def close(self, file_obj):
        rel, writing = self.files.pop(id(file_obj), ("", False))
        super().close(file_obj)
        try:
            file_obj.close()
        except OSError:
            pass
        if writing:
            self.session.open_files = max(0, self.session.open_files - 1)
            if imports.is_media(PurePosixPath(rel).name) and rel not in self.session.uploaded:
                self.session.uploaded.add(rel)
                t = self.session.tracker
                t.imp.files_done += 1
                t.tick(force=True)

    def remove(self, path):
        if self.upload_only and self._rel(path) not in self.session.created:
            self._denied("this inbox is upload-only: only files you just uploaded can be removed")
        rel = self._rel(path)
        super().remove(path)
        self._forget(rel)

    def _forget(self, rel):
        self.session.created.discard(rel)
        if rel in self.session.uploaded:
            self.session.uploaded.discard(rel)
            t = self.session.tracker
            t.imp.files_done = max(0, t.imp.files_done - 1)
            t.tick(force=True)

    def rename(self, oldpath, newpath):
        old, new = self._rel(oldpath), self._rel(newpath)
        if not new or PurePosixPath(new).name.startswith(".chf"):
            self._denied()
        if self.upload_only and (old not in self.session.created or os.path.lexists(self.map_path(newpath))):
            self._denied("this inbox is upload-only: only files you just uploaded can be renamed, to a new name")
        if os.path.islink(self.map_path(oldpath)):
            self._denied()
        super().rename(oldpath, newpath)
        was_up = old in self.session.uploaded
        if old in self.session.created:
            self.session.created.discard(old)
            self.session.created.add(new)
        if was_up:
            self.session.uploaded.discard(old)
        if self.session.tracker is not None and imports.is_media(PurePosixPath(new).name) and (
                was_up or new in self.session.created):
            if new not in self.session.uploaded:
                self.session.uploaded.add(new)
                if not was_up:
                    self.session.tracker.imp.files_done += 1
        elif was_up:
            self.session.tracker.imp.files_done = max(0, self.session.tracker.imp.files_done - 1)
        if self.session.tracker is not None:
            self.session.tracker.tick(force=True)

    def posix_rename(self, oldpath, newpath):
        return self.rename(oldpath, newpath)

    def rmdir(self, path):
        if self.upload_only:
            self._denied()
        return super().rmdir(path)

    def mkdir(self, path, attrs):
        rel = self._rel(path)
        if not rel or PurePosixPath(rel).name.startswith("."):
            self._denied("folder names can't start with a dot")
        return super().mkdir(path, attrs)

    def symlink(self, oldpath, newpath):
        self._denied("links aren't allowed")

    def link(self, oldpath, newpath):
        self._denied("links aren't allowed")

    def readlink(self, path):
        self._denied("links aren't allowed")

    # permissions, owners and times: accepted and ignored, so uploads from clients that set them don't fail
    def setstat(self, path, attrs):
        self.map_path(path)

    def lsetstat(self, path, attrs):
        self.map_path(path)

    def fsetstat(self, file_obj, attrs):
        return None


class _Conn(asyncssh.SSHServer):
    def __init__(self, inbox: "Inbox"):
        self.inbox = inbox
        self.peer = "?"
        self.conn = None
        self.fails = 0

    def connection_made(self, conn):
        self.conn = conn
        peer = conn.get_extra_info("peername")
        self.peer = peer[0] if peer else "?"
        if not self.inbox.allow_any and not home_address(self.peer):
            log.warning("sftp: refused a connection from outside the home network (%s)", self.peer)
            conn.close()
            return
        if self.inbox.lockout.wait(self.peer):
            log.info("sftp: refused a connection from %s (locked out after failed logins)", self.peer)
            conn.close()
            return
        self.inbox.sessions[conn] = Session(self.inbox, self.peer)

    def connection_lost(self, exc):
        sess = self.inbox.sessions.pop(self.conn, None)
        if sess is not None and sess.tracker is not None:
            self.inbox.finish(sess)

    def begin_auth(self, username):
        keys = self.inbox.login.authorized_keys()
        if keys and username == USER:
            try:
                self.conn.set_authorized_keys(asyncssh.import_authorized_keys(keys))
            except (ValueError, asyncssh.KeyImportError):
                log.warning("sftp: a stored public key couldn't be read")
        return True

    def password_auth_supported(self):
        return self.inbox.login.has_password()

    def public_key_auth_supported(self):
        return bool(self.inbox.login.authorized_keys())

    async def validate_password(self, username, password):
        if self.inbox.lockout.wait(self.peer):
            await asyncio.sleep(FAIL_DELAY)
            return False
        loop = asyncio.get_running_loop()
        ok = await loop.run_in_executor(None, self.inbox.login.check_password, username, password)
        if ok:
            return True
        self.fails += 1
        locked = self.inbox.lockout.fail(self.peer)
        log.warning("sftp: failed login from %s (%s)%s", self.peer,
                    "wrong user name" if username != USER else "wrong password",
                    ": locked out for a while" if locked else "")
        await asyncio.sleep(FAIL_DELAY)
        if locked:
            self.conn.close()
        return False

    def auth_completed(self):
        self.inbox.lockout.ok(self.peer)
        log.info("sftp: %s signed in", self.peer)


# --------------------------------------------------------------------------- the server, its thread and sorting
class Inbox:
    """Runs the SFTP server on its own thread and event loop; sorts finished uploads into the library."""

    def __init__(self, settings, hub, port: int = LISTEN_PORT, host: str = "0.0.0.0"):
        self.settings = settings
        self.hub = hub
        self.port, self.host = port, host
        self.login = Login(settings.data_dir)
        self.lockout = Lockout()
        self.sessions: dict = {}
        self.mode = "upload"
        self.allow_any = os.environ.get("SFTP_ALLOW_ANY_ADDRESS", "").strip().lower() in ("1", "true", "yes", "on")
        self.error: str | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server = None
        self._thread: threading.Thread | None = None
        self._sort_q: queue.Queue = queue.Queue()
        self._sorter: threading.Thread | None = None
        self._lock = threading.Lock()
        self._cancelled: set[str] = set()
        hub.cancel_handlers["sftp"] = self.cancel

    @property
    def running(self) -> bool:
        return self._server is not None

    def report(self, imp: Import, changed: bool):
        self.hub.update(imp)

    def session_of(self, conn) -> Session:
        s = self.sessions.get(conn)
        if s is None:                     # refused connections never get this far
            raise asyncssh.SFTPPermissionDenied("not signed in")
        return s

    # ----------------------------------------------------------- start and stop
    def start(self, timeout: float = 15) -> bool:
        with self._lock:
            if self.running:
                return True
            storage.ensure_dirs(self.settings)
            ready = threading.Event()
            self.error = None
            self._thread = threading.Thread(target=self._run, args=(ready,), name="sftp", daemon=True)
            self._thread.start()
            if self._sorter is None or not self._sorter.is_alive():
                self._sorter = threading.Thread(target=self._sort_loop, name="sftp-sort", daemon=True)
                self._sorter.start()
            ready.wait(timeout)
            return self.running

    def _run(self, ready: threading.Event):
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            key = host_key(self.settings.data_dir)
            self._server = loop.run_until_complete(asyncssh.create_server(
                lambda: _Conn(self), self.host, self.port, server_host_keys=[key],
                sftp_factory=lambda chan: InboxSFTP(chan, self), allow_scp=False, allow_pty=False,
                agent_forwarding=False, x11_forwarding=False, login_timeout=60, keepalive_interval=30,
                max_auth_tries=3, sftp_version=3, server_version="CheapHunterInbox"))
            log.info("sftp: inbox listening on port %d (%s)", self.port,
                     "upload only" if self.mode != "readwrite" else "read and write")
        except Exception as e:
            self.error = f"The SFTP inbox couldn't start: {e.strerror if isinstance(e, OSError) else e}"
            log.warning("sftp: %s", self.error)
            self._server = None
            ready.set()
            loop.close()
            self._loop = None
            return
        ready.set()
        loop.call_later(5, self._sweep_tick, True)
        try:
            loop.run_forever()
        finally:
            loop.close()

    def stop(self, timeout: float = 10):
        with self._lock:
            loop, srv = self._loop, self._server
            if loop is None or srv is None:
                return

            async def shut():
                srv.close()
                for conn in list(self.sessions):
                    conn.close()
                await srv.wait_closed()
                await asyncio.sleep(0.05)
            try:
                asyncio.run_coroutine_threadsafe(shut(), loop).result(timeout)
            except Exception:
                pass
            loop.call_soon_threadsafe(loop.stop)
            if self._thread is not None:
                self._thread.join(timeout)
            self._server = None
            self._loop = None
            log.info("sftp: inbox stopped")

    def drop_sessions(self):
        """Close every open connection (a new password or a removed key takes effect at once)."""
        loop = self._loop
        if loop is not None:
            for conn in list(self.sessions):
                loop.call_soon_threadsafe(conn.close)

    # ----------------------------------------------------------- sorting into the library
    def finish(self, sess: Session):
        self._sort_q.put(("session", sess))

    def cancel(self, imp_id: str):
        self._cancelled.add(imp_id)
        for conn, sess in list(self.sessions.items()):
            if sess.tracker is not None and sess.tracker.imp.id == imp_id and self._loop is not None:
                self._loop.call_soon_threadsafe(conn.close)

    def _sweep_tick(self, first=False):
        self._sort_q.put(("sweep", 0 if first else IDLE_SWEEP))
        if self._loop is not None and self._server is not None:
            self._loop.call_later(SWEEP_EVERY, self._sweep_tick)

    def _sort_loop(self):
        while True:
            kind, arg = self._sort_q.get()
            try:
                if kind == "session":
                    self._sort_session(arg)
                elif kind == "sweep":
                    self._sweep(arg)
                elif kind == "stop":
                    return
            except Exception:
                log.exception("sftp: sorting uploads failed")

    def _open_paths(self) -> set[str]:
        out = set()
        for s in list(self.sessions.values()):
            out |= s.created | s.uploaded
        return out

    def _sweep(self, min_age: float):
        inbox = storage.inbox_dir(self.settings)
        if not inbox.is_dir():
            return
        busy, now, files = self._open_paths(), time.time(), []
        for rel, size in imports.find_media(inbox):
            if rel in busy or rel.lower().endswith(PARTIAL_SUFFIXES):
                continue
            try:
                if now - (inbox / rel).stat().st_mtime < min_age:
                    continue
            except OSError:
                continue
            files.append(rel)
        if files:
            imp = Import(id=imports.new_id(), source="sftp", state="copying", safe_to_remove=False)
            tr = Tracker(imp, self.report)
            tr.state("copying", files_done=len(files))
            self._sort(tr, files)

    def _sort_session(self, sess: Session):
        files = sorted(r for r in sess.uploaded if not r.lower().endswith(PARTIAL_SUFFIXES))
        self._sort(sess.tracker, files)

    def _sort(self, tr: Tracker, files: list[str]):
        imp = tr.imp
        inbox, library = storage.inbox_dir(self.settings), storage.import_dir(self.settings)
        present = [(r, (inbox / r).stat().st_size) for r in files if (inbox / r).is_file()]
        imp.files_total = len(present)
        imp.files_done, imp.files_skipped = 0, 0
        imp.bytes_total = sum(n for _, n in present)
        cams = {_camera_of(r) for r, _ in present}
        imp.camera = cams.pop() if len(cams) == 1 else None
        if imp.id in self._cancelled:
            tr.state("cancelled", error="Stopped. The uploaded files stay in the inbox.")
            return
        tr.state("verifying")
        index = imports.Index(library)
        never = threading.Event()
        try:
            for rel, size in present:
                src = inbox / rel
                dest = library / rel
                if _same_device(src, library):
                    sha = imports._hash_file(src)
                    if index.has(sha):
                        src.unlink()
                        imp.files_skipped += 1
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        final = imports.unique_dest(dest)
                        os.rename(src, final)
                        index.add(sha, size, final.relative_to(library).as_posix(), "sftp")
                        imp.files_done += 1
                else:
                    if imports.copy_verified(src, dest, size, index, rel, "sftp", never, lambda n: None):
                        imp.files_done += 1
                    else:
                        imp.files_skipped += 1
                    src.unlink()
                _tidy(inbox, src.parent)
                tr.tick()
            tr.state("done")
            log.info("sftp: %d new photos and videos sorted into the library, %d were there already",
                     imp.files_done, imp.files_skipped)
        except imports.ImportError_ as e:
            tr.state("failed", error=str(e))
        except OSError as e:
            tr.state("failed", error=imports.plain_os_error(e, source="sftp"))
        finally:
            index.close()
            self._cancelled.discard(imp.id)

    def status(self) -> dict:
        return {"running": self.running, "error": self.error, "sessions": len(self.sessions)}


def _camera_of(rel: str) -> str:
    from .sources import camera_of, default_camera
    return default_camera(camera_of(rel))


def _same_device(a: Path, b: Path) -> bool:
    try:
        b.mkdir(parents=True, exist_ok=True)
        return a.stat().st_dev == b.stat().st_dev
    except OSError:
        return False


def _tidy(root: Path, d: Path):
    """Remove folders the sorting emptied (not the inbox itself)."""
    root = root.resolve()
    d = d.resolve()
    while d != root and root in d.parents:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent
