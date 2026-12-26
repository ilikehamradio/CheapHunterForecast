"""Backups: one .tar.gz with everything needed to rebuild the server's state, made by `chforecast backup` or the
web app's Settings → Backup and restore (the same format either way, so each reads the other's).

Included: forecast.db (a consistent copy made with SQLite's online backup API, safe while the server runs and
writes in WAL mode; it holds the settings, the setup state, properties, cameras, visits, share keys, forecasts, and
the crop embeddings and labels you made on the Teach page), trained_classifier.json (what the Teach page trained,
if anything), api_token (the admin token the app is paired with) and rclone/rclone.conf (cloud sign-ins and
storage passwords) with rclone/ssh/ (SFTP sources' trusted host keys and private keys). These secrets are why the
archive is mode 0600, and why it can be protected with a password (below).

Not included: photos (yours, read-only to the server, often large: back them up separately), models/ (large, and
downloaded again in one click; the CLI's --models adds them), thumbs/ (a cache, rebuilt on demand), .env (it lives
next to docker-compose.yml on the host, not in the data volume) and older backups.

Password protection: the whole .tar.gz is encrypted with AES-256-GCM in 1 MiB chunks (the STREAM construction:
each chunk's nonce holds its number and a last-chunk flag, so chunks can't be reordered, dropped or cut off), with a
key made from the password by scrypt. The file starts with MAGIC; a plain backup starts with gzip's own bytes.

A restore checks the archive strictly before anything is replaced (check_archive): regular files only (no links,
devices or folders), only the names a backup holds, no path tricks, a database that passes SQLite's integrity check
and whose schema this version can read.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import logging
import os
import re
import secrets
import shutil
import sqlite3
import struct
import tarfile
import tempfile
import time
import zlib
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

PREFIX = "forecast-backup-"
SUFFIX = ".tar.gz"
ENC_SUFFIX = ".tar.gz.enc"
NAME_RE = re.compile(re.escape(PREFIX) + r"(\d{8}-\d{6})(?:-(\d+))?" + re.escape(SUFFIX) + r"(?:\.enc)?$")
SECRETS = ("api_token", "rclone/rclone.conf",     # small files copied as they are, when present
           "sftp/login.json", "sftp/ssh_host_ed25519_key")   # the SFTP inbox: its login and host key (sftp.py)
SSH_RE = re.compile(r"^rclone/ssh/[A-Za-z0-9_-]{1,32}\.(key|known_hosts)$")   # SFTP sources (connect.py)
FILES = ("trained_classifier.json",)               # the same, not secret (training.TRAINED_FILE)
MODEL_RE = re.compile(r"^models/(?:[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}/){0,3}[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$")
DB_NAME = "forecast.db"
INFO_NAME = "BACKUP-INFO.txt"
PENDING = "restore-pending.tar.gz"                 # a restore the web app checked, applied at the next start
MAX_UNPACKED = 16 * 1024 ** 3                       # what a backup's members may add up to (a gzip bomb guard)
MAX_MEMBERS = 10_000

# encryption (see the module docstring)
MAGIC = b"CHFBKP\x00\x01"
CHUNK = 1024 * 1024
TAG = 16
SCRYPT_LOG_N, SCRYPT_R, SCRYPT_P = 17, 8, 1        # 128 MiB, about half a second
MAX_LOG_N = 20                                      # never more, whatever a file's header asks for
MAX_KDF_MEM = 1 << 30
HEADER = struct.Struct(">8sBBB16s7s")              # magic, log2 N, r, p, salt, nonce prefix


class BackupError(Exception):
    pass


class PasswordNeeded(BackupError):
    pass


class WrongPassword(BackupError):
    pass


def target_path(s, dest: str | None, now: datetime | None = None, encrypted: bool = False) -> Path:
    """DEST may be a file name (ending in .tar.gz or .tar.gz.enc) or a directory; the default is BACKUP_DIR or
    DATA_DIR/backups."""
    d = Path(dest) if dest else s.backup_dir
    if dest and (dest.endswith(SUFFIX) or dest.endswith(ENC_SUFFIX)) and not d.is_dir():
        return d
    ext = ENC_SUFFIX if encrypted else SUFFIX
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    p = d / f"{PREFIX}{stamp}{ext}"
    n = 1
    while p.exists():                               # two backups in the same second
        p = d / f"{PREFIX}{stamp}-{n}{ext}"
        n += 1
    return p


def download_name(encrypted: bool, now: datetime | None = None) -> str:
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"{PREFIX}{stamp}{ENC_SUFFIX if encrypted else SUFFIX}"


def snapshot_db(src_path: Path, dst_path: Path) -> None:
    """Copy the live database with the online backup API. One step, so it is one read transaction: a consistent
    snapshot even while another connection writes. The copy is switched out of WAL so it is a single file."""
    if not src_path.exists():
        raise BackupError(f"no database at {src_path}")
    src = sqlite3.connect(src_path, timeout=30)
    try:
        src.execute("PRAGMA busy_timeout = 30000")
        dst = sqlite3.connect(dst_path)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode = DELETE")
            check(dst)
        finally:
            dst.close()
    finally:
        src.close()


def check(con: sqlite3.Connection) -> None:
    r = con.execute("PRAGMA integrity_check").fetchone()[0]
    if r != "ok":
        raise BackupError(f"database copy failed its integrity check: {r}")


# --------------------------------------------------------------------------- encryption
def _key(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=1 << log_n, r=r, p=p, dklen=32,
                          maxmem=128 * r * ((1 << log_n) + p) + 32 * 1024 * 1024)


def _nonce(prefix: bytes, i: int, last: bool) -> bytes:
    return prefix + struct.pack(">IB", i, 1 if last else 0)


class Encryptor(io.RawIOBase):
    """A write-only file that encrypts what is written to it into `out` (see the module docstring)."""

    def __init__(self, out, password: str):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        if not password:
            raise BackupError("give a password")
        salt, self._prefix = secrets.token_bytes(16), secrets.token_bytes(7)
        self._header = HEADER.pack(MAGIC, SCRYPT_LOG_N, SCRYPT_R, SCRYPT_P, salt, self._prefix)
        self._aead = AESGCM(_key(password, salt, SCRYPT_LOG_N, SCRYPT_R, SCRYPT_P))
        self._out, self._buf, self._i = out, bytearray(), 0
        out.write(self._header)

    def writable(self):
        return True

    def write(self, b) -> int:
        self._buf += b
        while len(self._buf) > CHUNK:               # strictly more: the last chunk is written by close()
            self._emit(bytes(self._buf[:CHUNK]), last=False)
            del self._buf[:CHUNK]
        return len(b)

    def _emit(self, data: bytes, last: bool) -> None:
        if self._i >= 0xFFFFFFFF:
            raise BackupError("backup too large to encrypt")
        self._out.write(self._aead.encrypt(_nonce(self._prefix, self._i, last), data, self._header))
        self._i += 1

    def close(self):
        if not self.closed:
            self._emit(bytes(self._buf), last=True)
            self._buf = bytearray()
        super().close()


def is_encrypted(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(len(MAGIC)) == MAGIC


def decrypt(src: Path, dst: Path, password: str) -> None:
    """Decrypt src into dst (0600). Raises PasswordNeeded without a password, WrongPassword if the first chunk
    won't open, BackupError if the file is damaged or cut short. dst is only complete if this returns."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not password:
        raise PasswordNeeded("this backup is protected with a password: enter it")
    with open(src, "rb") as f:
        header = f.read(HEADER.size)
        if len(header) < HEADER.size:
            raise BackupError("the backup file is damaged (it's cut short)")
        magic, log_n, r, p, salt, prefix = HEADER.unpack(header)
        if magic != MAGIC or not (10 <= log_n <= MAX_LOG_N) or not (1 <= r <= 16) or not (1 <= p <= 4) \
                or 128 * r * (1 << log_n) > MAX_KDF_MEM:
            raise BackupError("not a CheapHunter Forecast backup, or one made by a newer version")
        aead = AESGCM(_key(password, salt, log_n, r, p))
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            i, block = 0, f.read(CHUNK + TAG)
            while True:
                nxt = f.read(CHUNK + TAG) if len(block) == CHUNK + TAG else b""
                last = not nxt
                if len(block) < TAG:
                    raise BackupError("the backup file is damaged (it's cut short)")
                try:
                    out.write(aead.decrypt(_nonce(prefix, i, last), block, header))
                except InvalidTag:
                    if i == 0:
                        raise WrongPassword("wrong password for this backup (or the file is damaged)") from None
                    raise BackupError("the backup file is damaged (part of it doesn't check out)") from None
                if last:
                    return
                block, i = nxt, i + 1


# --------------------------------------------------------------------------- making a backup
def write_archive(s, out: Path, models: bool = False, password: str | None = None) -> None:
    """Write a backup to `out` (created 0600; it must not exist yet). With a password, encrypted."""
    with tempfile.TemporaryDirectory(dir=s.data_dir, prefix=".backup-") as tmp:
        db_copy = Path(tmp) / DB_NAME
        snapshot_db(s.db_path, db_copy)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            sink = Encryptor(f, password) if password else f
            with tarfile.open(fileobj=sink, mode="w:gz") as tar:
                tar.add(db_copy, DB_NAME, filter=_private)
                for rel in (*SECRETS, *FILES):
                    p = s.data_dir / rel
                    if p.is_file():
                        tar.add(p, rel, filter=_private)
                ssh = s.data_dir / "rclone" / "ssh"
                for p in sorted(ssh.iterdir()) if ssh.is_dir() else ():
                    rel = f"rclone/ssh/{p.name}"
                    if p.is_file() and SSH_RE.match(rel):
                        tar.add(p, rel, filter=_private)
                if models and s.models_dir.is_dir():
                    for p in sorted(s.models_dir.rglob("*")):
                        rel = "models/" + p.relative_to(s.models_dir).as_posix()
                        if p.is_file() and not p.is_symlink() and MODEL_RE.match(rel):
                            tar.add(p, rel, filter=_private)
                info = tarfile.TarInfo(INFO_NAME)
                text = (f"CheapHunter Forecast backup, {datetime.now().isoformat(timespec='seconds')}\n"
                        "Restore: Settings > Backup and restore in the web app, or chforecast restore FILE "
                        "(see docs/setup-guide.md)\n").encode()
                info.size, info.mtime = len(text), int(time.time())
                tar.addfile(_private(info), io.BytesIO(text))
            if password:
                sink.close()


def create(s, dest: str | None = None, keep: int | None = None, models: bool = False,
           password: str | None = None) -> tuple[Path, list[Path]]:
    """Write the backup; returns its path and any older backups removed by --keep."""
    if keep is not None and keep < 1:
        raise BackupError("--keep must be 1 or more")
    out = target_path(s, dest, encrypted=bool(password))
    if not out.parent.exists():
        out.parent.mkdir(parents=True)
        os.chmod(out.parent, 0o700)                 # the backups hold secrets; `docker exec` runs with umask 0
    part = out.parent / f".{out.name}.{secrets.token_hex(4)}.part"
    try:
        write_archive(s, part, models=models, password=password)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    removed = rotate(out.parent, keep) if keep else []
    return out, removed


def _private(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.mode, info.uid, info.gid, info.uname, info.gname = 0o600, os.getuid(), os.getgid(), "", ""
    return info


def _order(p: Path):
    m = NAME_RE.match(p.name)
    return m.group(1), int(m.group(2) or 0)         # "...-120000.tar.gz" before "...-120000-1.tar.gz"


def rotate(d: Path, keep: int) -> list[Path]:
    """Keep the newest `keep` files named like our backups; never touch anything else in the folder."""
    ours = sorted((p for p in d.iterdir() if p.is_file() and NAME_RE.match(p.name)), key=_order)
    old = ours[:-keep] if len(ours) > keep else []
    for p in old:
        p.unlink()
    return old


# --------------------------------------------------------------------------- checking and restoring
ALLOWED = {DB_NAME, *SECRETS, *FILES, INFO_NAME}


def _secret(name: str) -> bool:
    return name in SECRETS or bool(SSH_RE.match(name))


def _allowed(name: str) -> bool:
    return name in ALLOWED or bool(SSH_RE.match(name)) or bool(MODEL_RE.match(name))


def _schema(con: sqlite3.Connection) -> int:
    bad = BackupError("not a CheapHunter Forecast backup (its database has no version)")
    try:
        row = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        return int(row[0]) if row else _raise(bad)
    except (sqlite3.DatabaseError, ValueError, TypeError):
        raise bad from None


def _raise(e):
    raise e


def check_archive(path: Path, work: Path) -> list[tarfile.TarInfo]:
    """Check a plain (decrypted) backup and extract it into the empty folder `work`. Returns its members. Raises
    BackupError, with the server left as it was, for anything a backup wouldn't hold."""
    from . import db
    try:
        with gzip.open(path, "rb") as g:            # all of it, so its checksum is checked too (tarfile stops early)
            n = 0
            while b := g.read(1024 * 1024):
                n += len(b)
                if n > MAX_UNPACKED + 1024 * 1024:
                    raise BackupError("not a CheapHunter Forecast backup (far too large inside)")
        with tarfile.open(path, "r:gz") as tar:
            members, seen, total = [], set(), 0
            for m in tar:                           # one by one, so a huge archive is turned down early
                n = m.name
                members.append(m)
                if len(members) > MAX_MEMBERS:
                    raise BackupError("not a CheapHunter Forecast backup (far too many files)")
                if not m.isreg():
                    raise BackupError("not a CheapHunter Forecast backup (it holds a link, folder or device: "
                                      f"{n[:80]!r})")
                if n.startswith("/") or "\\" in n or any(x in ("", ".", "..") for x in n.split("/")) \
                        or not _allowed(n):
                    raise BackupError(f"not a CheapHunter Forecast backup (unexpected {n[:80]!r})")
                if n in seen:
                    raise BackupError(f"not a CheapHunter Forecast backup ({n!r} is in it twice)")
                seen.add(n)
                total += m.size
                if total > MAX_UNPACKED:
                    raise BackupError("not a CheapHunter Forecast backup (far too large inside)")
            if DB_NAME not in seen:
                raise BackupError("not a CheapHunter Forecast backup (no forecast.db)")
            for m in members:                       # by hand: nothing but these checked names is ever written
                dst = work / m.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as out:
                    shutil.copyfileobj(tar.extractfile(m), out, 1024 * 1024)
    except BackupError:
        raise
    except (tarfile.TarError, EOFError, zlib.error, OSError, ValueError) as e:
        log.info("backup check: unreadable archive (%s)", type(e).__name__)
        raise BackupError("the backup file is damaged, or isn't a CheapHunter Forecast backup") from None
    try:
        con = sqlite3.connect(f"file:{work / DB_NAME}?mode=ro", uri=True)
        try:
            check(con)
            version = _schema(con)
        finally:
            con.close()
    except sqlite3.DatabaseError:
        raise BackupError("the backup's database is damaged") from None
    except BackupError as e:
        if "integrity" in str(e):
            raise BackupError("the backup's database is damaged") from None
        raise
    if version > db.SCHEMA_VERSION:
        raise BackupError("this backup was made by a newer version of CheapHunter Forecast: update this server "
                          "first, then restore it")
    if version < 1:
        raise BackupError("not a CheapHunter Forecast backup (unknown database version)")
    return members


def _plain(src: Path, tmp: Path, password: str | None) -> Path:
    """The archive itself, or its decrypted copy in tmp."""
    try:
        with open(src, "rb") as f:
            head = f.read(len(MAGIC))
    except OSError:
        raise BackupError(f"can't read {src}") from None
    if head == MAGIC:
        out = tmp / "decrypted.tar.gz"
        decrypt(src, out, password or "")
        return out
    if head[:2] != b"\x1f\x8b":
        raise BackupError("not a CheapHunter Forecast backup (unknown file type)")
    return src


def restore(s, archive: str, force: bool = False, password: str | None = None) -> list[str]:
    """Put a backup back into DATA_DIR. Stop the server first: the database is replaced, and its -wal/-shm files
    are removed, since a stale WAL next to a restored database would corrupt it.

    Everything a backup holds is replaced: the files a backup can hold (rclone.conf, SFTP keys, the trained head)
    that aren't in this one are removed. The api_token file stays if the backup has none (from a server that used
    API_TOKEN in .env), so the admin isn't locked out. models/ is only ever added to."""
    src = Path(archive)
    if not src.is_file():
        raise BackupError(f"no backup at {src}")
    if s.db_path.exists() and not force:
        raise BackupError(f"{s.db_path} exists: stop the server, then run again with --force to replace it")
    s.data_dir.mkdir(parents=True, exist_ok=True)
    restored = []
    with tempfile.TemporaryDirectory(dir=s.data_dir, prefix=".restore-") as tmp:
        work = Path(tmp) / "x"
        work.mkdir()
        members = check_archive(_plain(src, Path(tmp), password), work)
        names = {m.name for m in members}
        for m in members:
            if m.name == INFO_NAME:
                continue
            dst = s.models_dir / m.name[len("models/"):] if m.name.startswith("models/") else s.data_dir / m.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if m.name == DB_NAME:
                for side in ("-wal", "-shm", "-journal"):
                    Path(str(dst) + side).unlink(missing_ok=True)
            os.chmod(work / m.name, 0o600 if _secret(m.name) or m.name == DB_NAME else 0o644)
            if m.name.startswith("rclone/"):
                os.chmod(dst.parent, 0o700)
                os.chmod(s.data_dir / "rclone", 0o700)
            if m.name.startswith("sftp/"):
                os.chmod(dst.parent, 0o700)
            shutil.move(work / m.name, dst)
            restored.append(m.name)
        stale = [rel for rel in ("rclone/rclone.conf", "sftp/login.json", "sftp/ssh_host_ed25519_key", *FILES)
                 if rel not in names]
        ssh = s.data_dir / "rclone" / "ssh"
        stale += [f"rclone/ssh/{p.name}" for p in (sorted(ssh.iterdir()) if ssh.is_dir() else ())
                  if SSH_RE.match(f"rclone/ssh/{p.name}") and f"rclone/ssh/{p.name}" not in names]
        for rel in stale:
            (s.data_dir / rel).unlink(missing_ok=True)
    from .firstrun import drop_code
    from .photocache import clear
    drop_code(s.data_dir)                           # a restored server is set up already
    clear(s.data_dir)                               # thumbnails of the old database's photos
    return restored


# --------------------------------------------------------------------------- the web app's restore
def pending_path(s) -> Path:
    return s.data_dir / PENDING


def stage(s, upload: Path, password: str | None = None) -> dict:
    """Check an uploaded backup completely and keep its plain archive as DATA_DIR/restore-pending.tar.gz, put in
    place by apply_pending at the next start (nothing of the running server is touched). upload is removed."""
    from . import pairing
    try:
        with tempfile.TemporaryDirectory(dir=s.data_dir, prefix=".restore-") as tmp:
            plain = _plain(upload, Path(tmp), password)
            work = Path(tmp) / "x"
            work.mkdir()
            names = {m.name for m in check_archive(plain, work)}
            token = (work / "api_token").read_text().strip() if "api_token" in names else ""
            ready = Path(tmp) / "ready.tar.gz"
            if plain == upload:
                shutil.copyfile(upload, ready)
            else:
                os.replace(plain, ready)
            os.chmod(ready, 0o600)
            os.replace(ready, pending_path(s))
    finally:
        upload.unlink(missing_ok=True)
    tp = pairing.token_path(s.data_dir)
    current = s.api_token or (tp.read_text().strip() if tp.exists() else "")
    return {"files": sorted(n for n in names if n != INFO_NAME),
            "token_changes": bool(token) and not s.api_token and not secrets.compare_digest(str(token).encode("utf-8", "surrogateescape"), current.encode()),
            "env_token": bool(s.api_token)}


def apply_pending(s) -> list[str] | None:
    """At startup, before the database is opened: put a staged restore in place. The staged file is removed either
    way, so a bad one can't stop the server from starting."""
    p = pending_path(s)
    if not p.is_file():
        return None
    try:
        names = restore(s, str(p), force=True)
    except BackupError as e:
        log.error("restore from the web app failed, nothing was changed: %s", e)
        return None
    finally:
        p.unlink(missing_ok=True)
    log.info("restored a backup from the web app: %s", ", ".join(names))
    return names
