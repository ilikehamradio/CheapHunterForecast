"""Every storage the server reads photos from, all at once (Settings → Photos & storage → Folders & cameras).

A storage is one photo source spec (sources/__init__.py: `local:/photos`, this server's photo library, or
`rclone:<connection>:<folder>`), a row in the `sources` table. Photos are their storage, path and size
(photos.source_id), so the same path on two storages is two photos.

- Storage 1 is the photo source the server had before (db._migrate_10_to_11): every photo and folder from then is on
  it. `PHOTO_SOURCE` in .env only names it on a new server (seed).
- Rows are never deleted: a removed storage keeps its row (removed_at), so its photos keep pointing at it, and
  adding the same place again brings it back with its photos.
- Exactly one storage is the **default**: where SD-card imports, the SFTP inbox and uploads with no other choice
  are written (forward.py, uploads.py). With one storage, it's the default. When the default is stopped or removed
  the next storage that can take writes takes over (settle), and the owner is told (the note it returns, kept in
  meta until seen).
- The server's settings keep `source` = the default storage's spec, so everything that speaks of "the photo source"
  (Sync photos with storage, moving it a folder up or down, uploads) means the default storage unless told
  otherwise.

Nothing here contacts a storage: only the database and rclone.conf (for names; never a secret).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from . import connect, sharelink
from .sources import TOP

log = logging.getLogger(__name__)

NOTE_META = "default_storage_note"       # the last time the default moved by itself (JSON), until the owner saw it


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- rows
def rows(con, removed: bool = False) -> list[dict]:
    """Storages, oldest first: the removed ones too with removed=True. Never the unnamed placeholder row."""
    q = "SELECT * FROM sources WHERE spec != ''" + ("" if removed else " AND removed_at IS NULL")
    return [dict(r) for r in con.execute(q + " ORDER BY source_id")]


def active(con) -> list[dict]:
    """The storages read now: not stopped, not removed."""
    return [r for r in rows(con) if r["enabled"]]


def get(con, sid: int) -> dict | None:
    r = con.execute("SELECT * FROM sources WHERE source_id = ?", (sid,)).fetchone()
    return dict(r) if r else None


def by_spec(con, spec: str) -> dict | None:
    r = con.execute("SELECT * FROM sources WHERE spec = ?", (norm(spec),)).fetchone()
    return dict(r) if r else None


def norm(spec: str) -> str:
    """One spelling per place: no trailing '/' (but 'local:/' and 'rclone:name:' stay as they are)."""
    spec = (spec or "").strip()
    if spec.startswith("local:"):
        path = spec[len("local:"):].rstrip("/")
        return "local:" + (path or "/")
    if spec.startswith("rclone:") and spec.count(":") >= 2:
        name, _, folder = spec[len("rclone:"):].partition(":")
        return f"rclone:{name}:{folder.rstrip('/')}" if folder.strip("/") else f"rclone:{name}:"
    return spec


def seed(con, spec: str) -> None:
    """Name storage 1 after the photo source setting, once (a new server, or the first start after the upgrade).
    Inside the caller's transaction."""
    spec = norm(spec)
    r = get(con, 1)
    if r is None:
        con.execute("INSERT INTO sources (source_id, spec, enabled, is_default, added_at) VALUES (1, ?, 1, 1, ?)",
                    (spec, now_utc()))
    elif not r["spec"] and spec and by_spec(con, spec) is None:
        con.execute("UPDATE sources SET spec = ? WHERE source_id = 1", (spec,))


def add(con, spec: str) -> tuple[int, bool]:
    """Add a storage (or bring a removed or stopped one back, with its photos). Returns (id, it was there)."""
    spec = norm(spec)
    r = by_spec(con, spec)
    if r is not None:
        con.execute("UPDATE sources SET removed_at = NULL, enabled = 1 WHERE source_id = ?", (r["source_id"],))
        return r["source_id"], r["removed_at"] is None and bool(r["enabled"])
    sid = con.execute("INSERT INTO sources (spec, enabled, is_default, added_at) VALUES (?, 1, 0, ?)",
                      (spec, now_utc())).lastrowid
    return sid, False


def repoint(con, sid: int, spec: str) -> None:
    """The same storage at another place (its folder moved one level up or down, or the photo source set to
    another folder): its photos stay on it."""
    spec = norm(spec)
    other = by_spec(con, spec)
    if other is not None and other["source_id"] != sid:
        # a storage removed from there once, with no photos left, makes way; anything else is a storage of its own
        if other["removed_at"] is None or con.execute("SELECT 1 FROM photos WHERE source_id = ? LIMIT 1",
                                                      (other["source_id"],)).fetchone():
            raise ValueError("that place is another storage already")
        for table in ("folder_cameras", "uploaded_files", "sources"):
            con.execute(f"DELETE FROM {table} WHERE source_id = ?", (other["source_id"],))
    con.execute("UPDATE sources SET spec = ? WHERE source_id = ?", (spec, sid))


def set_enabled(con, sid: int, on: bool) -> None:
    con.execute("UPDATE sources SET enabled = ? WHERE source_id = ? AND removed_at IS NULL", (int(bool(on)), sid))


def remove(con, sid: int) -> None:
    con.execute("UPDATE sources SET removed_at = ?, enabled = 0 WHERE source_id = ?", (now_utc(), sid))   # settle moves the default


def default_id(con) -> int | None:
    r = con.execute("SELECT source_id FROM sources WHERE is_default = 1 AND removed_at IS NULL AND enabled = 1 "
                    "AND spec != '' ORDER BY source_id LIMIT 1").fetchone()
    return r[0] if r else None


def make_default(con, sid: int) -> None:
    con.execute("UPDATE sources SET is_default = CASE WHEN source_id = ? THEN 1 ELSE 0 END", (sid,))


def settle(con, can_write, labels: dict[int, str] | None = None, why: str = "") -> dict | None:
    """Exactly one default among the storages read now. If the default is stopped, removed or gone, the next one
    that can take writes (can_write(spec) is None) takes over, else the next one at all, and a note says so (kept
    in meta for the card and the Status page; returned for the answer to the owner's click). None: nothing moved.
    Inside the caller's transaction."""
    act = active(con)
    old = con.execute("SELECT source_id, spec FROM sources WHERE is_default = 1 ORDER BY source_id LIMIT 1").fetchone()
    cur = default_id(con)
    if cur is not None:
        con.execute("UPDATE sources SET is_default = 0 WHERE source_id != ? AND is_default = 1", (cur,))
        return None
    if not act:
        return None
    pick = next((r for r in act if can_write(r["spec"]) is None), act[0])
    make_default(con, pick["source_id"])
    if old is None or old["spec"] == "":
        return None                          # the first storage there is: nothing moved
    labels = labels or {}
    note = {"from": labels.get(old["source_id"]) or old["spec"], "to": labels.get(pick["source_id"]) or pick["spec"],
            "from_id": old["source_id"], "to_id": pick["source_id"], "why": why or "it isn't read any more",
            "writable": can_write(pick["spec"]) is None, "at": now_utc()}
    note["message"] = (f"The default storage is now {note['to']}: {note['from']} {note['why']}. New SD-card imports, "
                       "SFTP-inbox photos and uploads go there."
                       + ("" if note["writable"] else " It can't take writes, so they wait on this server until "
                                                      "you pick a default storage that can."))
    con.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (NOTE_META, json.dumps(note)))
    log.warning("storages: %s", note["message"])
    return note


def note(con) -> dict | None:
    r = con.execute("SELECT value FROM meta WHERE key = ?", (NOTE_META,)).fetchone()
    try:
        return json.loads(r[0]) if r else None
    except ValueError:
        return None


def clear_note(con) -> None:
    con.execute("DELETE FROM meta WHERE key = ?", (NOTE_META,))


# --------------------------------------------------------------------------- names, in plain words
# kind -> (short name for "NAS › creek", the box's header "On your NAS (SMB)")
KINDS = {
    "smb": ("NAS", "On your NAS (SMB)"),
    "sftp": ("SFTP", "On your server (SFTP)"),
    "webdav": ("WebDAV", "On your server (WebDAV)"),
    "nextcloud": ("Nextcloud", "On Nextcloud"),
    "owncloud": ("ownCloud", "On ownCloud"),
    "s3": ("S3", "On S3"),
    "b2": ("B2", "On Backblaze B2"),
    "drive": ("Drive", "On Google Drive"),
    "onedrive": ("OneDrive", "On OneDrive"),
    "link": ("Shared link", "On a shared link"),
    "library": ("This server", "On this server"),
    "local": ("Folder", "On this server"),
    "gone": ("Removed connection", "A connection that was removed"),
}


def describe(spec: str, data_dir: Path, library_spec: str = "") -> dict:
    """{kind, short, where, name, detail}: the words for a storage. name: what it is ("Photo library", the
    connection's service, "Folder /photos"); detail: server and folder, never a secret."""
    spec = norm(spec)
    if spec.startswith("local:"):
        path = spec[len("local:"):]
        if library_spec and spec == norm(library_spec):
            return {"kind": "library", "short": KINDS["library"][0], "where": KINDS["library"][1],
                    "name": "Photo library", "detail": "the USB drive or this server's own disk"}
        return {"kind": "local", "short": KINDS["local"][0], "where": KINDS["local"][1], "name": "Folder " + path,
                "detail": "a folder on this server"}
    name, _, folder = spec[len("rclone:"):].partition(":")
    opts = connect.conf_section(data_dir, name) or {}
    folder = folder.strip("/")
    where_in = "folder " + folder if folder else "top folder"
    if sharelink.is_link_remote(name):
        label, det = sharelink.describe(opts)
        kind = "link"
    elif not opts:
        return {"kind": "gone", "short": KINDS["gone"][0], "where": KINDS["gone"][1], "name": name,
                "detail": where_in}
    else:
        typ = (opts.get("type") or "").lower()
        label, det = connect.type_label(typ, opts), connect.describe(opts)
        kind = opts.get("vendor") if typ == "webdav" and opts.get("vendor") in ("nextcloud", "owncloud") else typ
    short, where = KINDS.get(kind, (label, "On " + label))
    if kind == "s3" and label not in ("S3", "S3-compatible"):
        short, where = label, f"On {label} (S3)"            # "On Wasabi (S3)"
    if kind == "s3" and folder:
        bucket = folder.split("/", 1)[0]
        where_in = "bucket " + bucket + ("" if "/" not in folder else ", folder " + folder.split("/", 1)[1])
    return {"kind": kind, "short": short, "where": where, "name": label,
            "detail": " · ".join(x for x in (det, where_in) if x)}


def labelled(rs: list[dict], data_dir: Path, library_spec: str = "") -> list[dict]:
    """The rows with their words, the short names made unique ("NAS", "NAS 2") so a folder's place is never in
    doubt: "NAS › creek"."""
    out, seen = [], {}
    for r in rs:
        d = describe(r["spec"], data_dir, library_spec)
        n = seen[d["short"]] = seen.get(d["short"], 0) + 1
        if n > 1:
            d["short"] = f"{d['short']} {n}"
        out.append({**r, **d})
    return out


def place(short: str, folder: str) -> str:
    """'NAS › creek'; the loose and dated photos at the top as 'NAS › top folder'."""
    return f"{short} › " + ("top folder" if folder == TOP else folder)


# --------------------------------------------------------------------------- the storages read now, opened
class Missing:
    """A storage that isn't read now (stopped, removed, or never set): lists and reads nothing, says why."""
    paused = True

    def __init__(self, sid):
        self.sid = sid
        self.MESSAGE = "Paused: this storage isn't read now (Settings → Photos & storage → Folders and cameras)."

    def describe(self) -> str:
        return "a storage that isn't read now"

    def list(self):
        raise RuntimeError(self.MESSAGE)

    def read(self, path):
        raise RuntimeError(self.MESSAGE)


class _Skip:
    def __init__(self, op: "Open"):
        self.op = op

    def __contains__(self, sid) -> bool:
        src = self.op.srcs.get(sid)
        return src is None or bool(getattr(src, "paused", False)) or sid in self.op.down


class Open:
    """The storages read now: id -> opened photo source (sources.LocalSource, RcloneSource, or a paused one). The
    worker reads each photo from its own storage (pipeline.process_one: for_id, skip, last_sid), each with its
    own read limit and shared connection (sources/pool.py), so a strict limit on a NAS stays that NAS's."""

    def __init__(self, srcs: dict | None = None, default: int | None = None, specs: dict | None = None):
        self.srcs: dict[int, object] = dict(srcs or {})
        self.specs: dict[int, str] = dict(specs or {})
        self.default = default
        self.down: set[int] = set()          # storages whose last listing failed: their photos wait
        self.last_sid: int | None = None

    def for_id(self, sid):
        src = self.srcs.get(sid)
        return src if src is not None else Missing(sid)

    def spec(self, sid) -> str:
        return self.specs.get(sid, "")

    def skip(self) -> _Skip:
        return _Skip(self)

    def items(self):
        return list(self.srcs.items())
