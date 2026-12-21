"""`chforecast backup` and `chforecast restore`: one .tar.gz with everything needed to rebuild the server's state.

Included: forecast.db (a consistent copy made with SQLite's online backup API, safe while the server runs and
writes in WAL mode; it holds the settings, properties, cameras, visits, share keys, forecasts, and the crop
embeddings and labels you made on the Teach page), trained_classifier.json (what the Teach page trained, if
anything), api_token and rclone/rclone.conf (cloud sign-ins and storage passwords) with rclone/ssh/ (SFTP sources'
trusted host keys and private keys). These secrets are why the archive is mode 0600.

Not included: photos (yours, read-only to the server, often large: back them up separately), models/ (large; copy
them again from where you exported them, or pass --models), thumbs/ (a cache, rebuilt on demand), .env (it lives
next to docker-compose.yml on the host, not in the data volume) and older backups.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import time
from datetime import datetime
from pathlib import Path

PREFIX = "forecast-backup-"
SUFFIX = ".tar.gz"
NAME_RE = re.compile(re.escape(PREFIX) + r"(\d{8}-\d{6})(?:-(\d+))?" + re.escape(SUFFIX) + "$")
SECRETS = ("api_token", "rclone/rclone.conf")      # small files copied as they are, when present
SSH_RE = re.compile(r"^rclone/ssh/[A-Za-z0-9_-]{1,32}\.(key|known_hosts)$")   # SFTP sources (connect.py)
FILES = ("trained_classifier.json",)               # the same, not secret (training.TRAINED_FILE)
DB_NAME = "forecast.db"


class BackupError(Exception):
    pass


def target_path(s, dest: str | None, now: datetime | None = None) -> Path:
    """DEST may be a file name (ending in .tar.gz) or a directory; the default is BACKUP_DIR or DATA_DIR/backups."""
    d = Path(dest) if dest else s.backup_dir
    if dest and dest.endswith(SUFFIX) and not d.is_dir():
        return d
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    p = d / f"{PREFIX}{stamp}{SUFFIX}"
    n = 1
    while p.exists():                               # two backups in the same second
        p = d / f"{PREFIX}{stamp}-{n}{SUFFIX}"
        n += 1
    return p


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


def create(s, dest: str | None = None, keep: int | None = None, models: bool = False) -> tuple[Path, list[Path]]:
    """Write the backup; returns its path and any older backups removed by --keep."""
    if keep is not None and keep < 1:
        raise BackupError("--keep must be 1 or more")
    out = target_path(s, dest)
    if not out.parent.exists():
        out.parent.mkdir(parents=True)
        os.chmod(out.parent, 0o700)                 # the backups hold secrets; `docker exec` runs with umask 0
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".backup-") as tmp:
        db_copy = Path(tmp) / DB_NAME
        snapshot_db(s.db_path, db_copy)
        part = Path(tmp) / "archive.part"
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f, tarfile.open(fileobj=f, mode="w:gz") as tar:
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
                    if p.is_file():
                        tar.add(p, "models/" + p.relative_to(s.models_dir).as_posix(), filter=_private)
            info = tarfile.TarInfo("BACKUP-INFO.txt")
            text = (f"CheapHunter Forecast backup, {datetime.now().isoformat(timespec='seconds')}\n"
                    f"Restore: chforecast restore FILE (see docs/setup-guide.md)\n").encode()
            info.size, info.mtime = len(text), int(time.time())
            tar.addfile(_private(info), io.BytesIO(text))
        os.replace(part, out)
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


ALLOWED = {DB_NAME, *SECRETS, *FILES, "BACKUP-INFO.txt"}


def _secret(name: str) -> bool:
    return name in SECRETS or bool(SSH_RE.match(name))


def _allowed(name: str) -> bool:
    return name in ALLOWED or bool(SSH_RE.match(name)) or (name.startswith("models/") and ".." not in name.split("/"))


def restore(s, archive: str, force: bool = False) -> list[str]:
    """Put a backup back into DATA_DIR. Stop the server first: the database is replaced, and its -wal/-shm files
    are removed, since a stale WAL next to a restored database would corrupt it."""
    src = Path(archive)
    if not src.is_file():
        raise BackupError(f"no backup at {src}")
    if s.db_path.exists() and not force:
        raise BackupError(f"{s.db_path} exists: stop the server, then run again with --force to replace it")
    s.data_dir.mkdir(parents=True, exist_ok=True)
    restored = []
    with tarfile.open(src, "r:gz") as tar, tempfile.TemporaryDirectory(dir=s.data_dir, prefix=".restore-") as tmp:
        members = [m for m in tar.getmembers() if m.isfile()]
        bad = [m.name for m in members if not _allowed(m.name)]
        if bad:
            raise BackupError(f"not a CheapHunter Forecast backup (unexpected {bad[0]!r})")
        if DB_NAME not in {m.name for m in members}:
            raise BackupError("not a CheapHunter Forecast backup (no forecast.db)")
        kw = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        tar.extractall(tmp, members=members, **kw)
        con = sqlite3.connect(Path(tmp) / DB_NAME)
        try:
            check(con)
        finally:
            con.close()
        for m in members:
            if m.name == "BACKUP-INFO.txt":
                continue
            dst = s.models_dir / m.name[len("models/"):] if m.name.startswith("models/") else s.data_dir / m.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if m.name == DB_NAME:
                for side in ("-wal", "-shm", "-journal"):
                    Path(str(dst) + side).unlink(missing_ok=True)
            if _secret(m.name):
                os.chmod(Path(tmp) / m.name, 0o600)
            if m.name.startswith("rclone/"):
                os.chmod(dst.parent, 0o700)
                os.chmod(s.data_dir / "rclone", 0o700)
            shutil.move(Path(tmp) / m.name, dst)
            restored.append(m.name)
    return restored
