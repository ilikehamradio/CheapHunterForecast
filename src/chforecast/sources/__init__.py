"""Photo sources: where the user's trail-camera photos live. Read-only: sources never write or delete."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..profiles import UBIA_THUMB_RE

DATE_DIR = re.compile(r"^\d{1,4}[-_.]\d{1,2}[-_.]\d{1,4}$")


@dataclass(frozen=True)
class Entry:
    path: str        # relative, '/'-separated
    size: int


def wanted(path: str, names_in_dir: set[str]) -> bool:
    p = PurePosixPath(path)
    if any(part.startswith((".", "_")) for part in p.parts[:-1]):
        return False
    if not p.name.lower().endswith((".jpg", ".jpeg")):
        return False
    if UBIA_THUMB_RE.match(p.name) and p.name[:-4] + "H.jpg" in names_in_dir:
        return False          # thumbnail of a full-size photo that's also there
    return True


def camera_of(path: str) -> str:
    """Camera id = the top folder (one folder per camera). Date-named folders (a card dumped as
    '10-03-2026/') or files at the root belong to camera 'main'."""
    parts = PurePosixPath(path).parts
    if len(parts) < 2 or DATE_DIR.match(parts[0]):
        return "main"
    return parts[0]


def _filter(entries: list[Entry]) -> list[Entry]:
    by_dir: dict[str, set[str]] = {}
    for e in entries:
        p = PurePosixPath(e.path)
        by_dir.setdefault(str(p.parent), set()).add(p.name)
    return sorted((e for e in entries if wanted(e.path, by_dir[str(PurePosixPath(e.path).parent)])),
                  key=lambda e: e.path)


class LocalSource:
    def __init__(self, root: str):
        self.root = Path(root)

    def describe(self) -> str:
        return f"local folder {self.root}"

    def list(self) -> list[Entry]:
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if not d.startswith((".", "_"))]
            for fn in filenames:
                full = Path(dirpath) / fn
                try:
                    out.append(Entry(full.relative_to(self.root).as_posix(), full.stat().st_size))
                except OSError:
                    continue
        return _filter(out)

    def read(self, path: str) -> bytes:
        full = (self.root / path).resolve()
        if self.root.resolve() not in full.parents:
            raise ValueError(f"path outside the source: {path}")
        return full.read_bytes()


class RcloneSource:
    """An rclone remote (SFTP, SMB, WebDAV, Nextcloud, S3, B2, read-only Google Drive or OneDrive; connect.problem()
    decides which kinds are used).
    The remote is configured once with `rclone config` (stored in /data/rclone/rclone.conf)."""

    def __init__(self, remote: str, config: Path | None = None):
        self.remote = remote.rstrip("/")
        self.config = config
        self.env = dict(os.environ)
        if config:
            self.env["RCLONE_CONFIG"] = str(config)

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

    def list(self) -> list[Entry]:
        items = json.loads(self._run("lsjson", "-R", "--files-only", "--no-mimetype", "--no-modtime",
                                     self.remote) or "[]")
        return _filter([Entry(i["Path"], int(i["Size"])) for i in items])

    def read(self, path: str) -> bytes:
        return self._run("cat", f"{self.remote}/{path}", binary=True)


def open_source(spec: str, data_dir: Path):
    kind, _, rest = spec.partition(":")
    if kind == "local":
        return LocalSource(rest)
    if kind == "rclone":
        return RcloneSource(rest, data_dir / "rclone" / "rclone.conf")
    raise ValueError(f"PHOTO_SOURCE must start with local: or rclone: (got {spec!r})")
