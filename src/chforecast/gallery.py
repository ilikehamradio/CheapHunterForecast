"""The Gallery: every processed photo, newest first, like a phone's photo app (routes: gallery_web.py). Admin only.

What's in it: photos with status 'done', animals or not. Exact copies (duplicate) and files that couldn't be read
(error) are left out. A photo whose stored time can't be used (none, or db.TS_OK says no) counts as undated and comes
after every dated one.

The list is read by position (ts, photo_id) from its own index (photos_gallery), never by counting rows from the top:
page 400 costs what page 1 does, and a photo added meanwhile moves nothing. Nothing here writes to the photos.

Small pictures show the whole photo. They're kept in their own folder inside the thumbnail cache (emptied with it on a
restore or merge), at most CACHE_MAX bytes: the ones not looked at for longest go first.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import shutil
import threading
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageFile, ImageOps

from . import db, extract, photocache
from .models import DEER
from .sources import LocalSource, parent_and_name, pool

log = logging.getLogger(__name__)

MAX_ID = 2 ** 63 - 1
THUMB_PX = 360
FULL_PX = 1600
FILE_MAX = 200_000_000           # bytes: a bigger "photo" isn't opened (it can still be saved)
PIXELS_MAX = 64_000_000          # a bigger JPEG is opened at half its size: 64 MP is 190 MB of memory already


# --------------------------------------------------------------------------- the list
_DATED = "ts IS NOT NULL AND " + db.TS_OK
_UNDATED = f"(ts IS NULL OR NOT {db.TS_OK})"
# named, so every SQLite version reads this small index (it holds all the list needs) and not the photos table
_FROM = "FROM photos AS p INDEXED BY photos_gallery WHERE status = 'done'"


def encode_cursor(ts: str | None, pid: int) -> str:
    return base64.urlsafe_b64encode(json.dumps([ts, pid], separators=(",", ":")).encode()).decode().rstrip("=")


def decode_cursor(text: str) -> tuple[str | None, int]:
    """(time or None, photo id) of the last photo of the page before. ValueError for anything this server didn't make."""
    bad = ValueError("that isn't a place in the gallery: start from the top")
    if not 0 < len(text) <= 100 or not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise bad
    try:
        v = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
    except (ValueError, RecursionError):
        raise bad from None
    if (not isinstance(v, list) or len(v) != 2 or type(v[1]) is not int or not 0 < v[1] <= MAX_ID
            or not (v[0] is None or db.usable_ts(v[0]))):
        raise bad
    return v[0], v[1]


def day_after(day: str) -> str | None:
    """The day after a YYYY-MM-DD day (None: there is none, 9999-12-31). ValueError when it isn't a real day."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        raise ValueError("until is a day: YYYY-MM-DD")
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise ValueError(f"{day} isn't a day in the calendar") from None
    return None if d == date.max else (d + timedelta(days=1)).isoformat()


def _cams(cameras) -> tuple[str, list]:
    """cameras: None for every one (photos without a camera too); an empty list is no camera at all, so no photo
    (IN (NULL): SQLite can't plan an empty list with INDEXED BY)."""
    return ("", []) if cameras is None else (f" AND camera IN ({','.join('?' * len(cameras)) or 'NULL'})", list(cameras))


def _only(cameras, may) -> tuple[str, list]:
    """_cams, and `may`: (condition on photos p, its values) for the photos the caller may open (web.open_photo)."""
    sql, args = _cams(cameras)
    return (sql + " AND " + may[0], [*args, *may[1]]) if may else (sql, args)


# What a photo counts as is what the season counts it as: its sightings, and nothing else (pipeline.sighting_values). The
# owner's fixes, "Not an animal", repeat false triggers, two boxes on one animal and bursts are settled in them already.
def with_animal(labels) -> tuple[str, list]:
    """(condition on photos p, its values): a photo with one of these animals in it."""
    return (f"p.photo_id IN (SELECT x.photo_id FROM sightings x WHERE x.label IN ({','.join('?' * len(labels)) or 'NULL'}))",
            list(labels))


# Nothing counted. A photo without a usable date is never counted, so one the detector found something in isn't
# called empty: what's in it isn't known.
NO_ANIMAL = ("p.photo_id NOT IN (SELECT x.photo_id FROM sightings x) AND NOT (" + _UNDATED + " AND EXISTS "
             "(SELECT 1 FROM detections d WHERE d.photo_id = p.photo_id AND d.cat = 'animal'))", [])


def both(*conds) -> tuple[str, list] | None:
    """All of these (condition, values), without the ones that are None; None: none was left."""
    conds = [c for c in conds if c]
    return (" AND ".join(f"({c[0]})" for c in conds), [a for c in conds for a in c[1]]) if conds else None


def count(con, cameras=None, may=None) -> int:
    sql, args = _only(cameras, may)
    return con.execute(f"SELECT count(*) {_FROM}{sql}", args).fetchone()[0]


def animals(con, cameras=None, may=None) -> tuple[dict[str, int], int]:
    """({label: how many photos have it}, how many have any deer), of the photos days() counts."""
    sql, args = _only(cameras, may)
    rows = con.execute(f"SELECT x.label, count(*) FROM sightings x WHERE x.photo_id IN (SELECT p.photo_id {_FROM}{sql}) "
                       "GROUP BY x.label", args).fetchall()
    n = {r[0]: r[1] for r in rows if r[0] != "none"}
    deer = [lab for lab in DEER if lab in n]
    return n, n[deer[0]] if len(deer) == 1 else count(con, cameras, both(may, with_animal(deer))) if deer else 0


def page(con, limit: int, cursor: tuple[str | None, int] | None = None, cameras=None, before: str | None = None,
         may=None) -> dict:
    """One page. before: only photos before this day (YYYY-MM-DD), and the undated ones. may: _only."""
    cam_sql, cam_args = _only(cameras, may)
    rows: list = []
    if cursor is None or cursor[0] is not None:
        where, args = cam_sql, list(cam_args)
        if before is not None:
            where, args = where + " AND ts < ?", [*args, before]
        if cursor is not None:
            where, args = where + " AND (ts, photo_id) < (?, ?)", [*args, *cursor]
        rows = con.execute(f"SELECT photo_id, ts, camera {_FROM}{where} AND {_DATED} "
                           "ORDER BY ts DESC, photo_id DESC LIMIT ?", (*args, limit + 1)).fetchall()
    out = [(r[0], r[1], r[2]) for r in rows]
    if len(out) <= limit:
        where, args = cam_sql, list(cam_args)
        if cursor is not None and cursor[0] is None:
            where, args = where + " AND photo_id < ?", [*args, cursor[1]]
        out += [(r[0], None, r[1]) for r in con.execute(
            f"SELECT photo_id, camera {_FROM}{where} AND {_UNDATED} ORDER BY photo_id DESC LIMIT ?",
            (*args, limit + 1 - len(out)))]
    more, out = len(out) > limit, out[:limit]
    ids = [x[0] for x in out]
    size = dict(tuple(r) for r in con.execute(f"SELECT photo_id, size FROM photos WHERE photo_id IN ({','.join('?' * len(ids))})", ids))
    return {"photos": [{"id": p, "ts": ts, "camera": cam, "size": size.get(p), "w": None, "h": None} for p, ts, cam in out],
            "next": encode_cursor(out[-1][1], out[-1][0]) if more else None}


def days(con, cameras=None, may=None) -> dict:
    """How many photos each day has, newest first; the undated ones; and all of them together."""
    cam_sql, args = _only(cameras, may)
    # the day first, the check once for each photo: a day never counts a photo page() lists as undated
    rows = con.execute(f"SELECT CASE WHEN {_DATED} THEN substr(ts, 1, 10) END AS day, count(*) {_FROM}{cam_sql} "
                       "GROUP BY day ORDER BY day DESC", args).fetchall()
    dated = [[r[0], r[1]] for r in rows if r[0] is not None]
    undated = sum(r[1] for r in rows if r[0] is None)
    return {"days": dated, "undated": undated, "total": undated + sum(n for _, n in dated)}


# --------------------------------------------------------------------------- one photo
class CantOpen(Exception):
    """The photo can't be shown: kind and reason from photocache.classify (no secrets)."""
    def __init__(self, kind: str, reason: str):
        super().__init__(reason)
        self.kind, self.reason = kind, reason


def photo_row(con, pid: int, cameras=None):
    """(path, size, storage id) of a photo in the gallery, or None. cameras: only one of these cameras' (_cams)."""
    if not 0 < pid <= MAX_ID:
        return None
    cam_sql, args = _cams(cameras)
    r = con.execute(f"SELECT path, size, source_id FROM photos WHERE photo_id = ? AND status = 'done'{cam_sql}",
                    (pid, *args)).fetchone()
    return None if r is None else (r["path"], r["size"], r["source_id"])


def photo_rows(con, ids: list[int], cameras=None, may=None) -> dict:
    """photo id -> its row, of those of `ids` that are in the gallery (and on one of `cameras`, _cams)."""
    cam_sql, args = _only(cameras, may)
    return {r["photo_id"]: r for r in con.execute(
        "SELECT photo_id, path, source_id, ts FROM photos p WHERE status = 'done' "
        f"AND photo_id IN ({','.join('?' * len(ids))}){cam_sql}", (*ids, *args))}


def read(source, path: str) -> bytes:
    try:
        return source.read(path)
    except pool.Cancelled:
        raise
    except Exception as e:
        raise CantOpen(*photocache.classify(source, e)) from None


def local_file(source, path: str) -> Path | None:
    """The photo's file, when it's on this computer (sent from the disk, never held in memory); None: read it."""
    if not isinstance(source, LocalSource):
        return None
    try:
        f = source.file(path)
        with open(f, "rb"):
            return f
    except Exception as e:
        raise CantOpen(*photocache.classify(source, e)) from None


_big = threading.Lock()          # one full-size picture in memory at a time


def picture(raw: bytes, px: int | None) -> bytes:
    """The whole photo, upright, as a JPEG of at most px on its long side (None: full size). Written from the pixels
    alone: no EXIF, GPS, maker notes, comments or color profile of the file."""
    if len(raw) > FILE_MAX:
        raise CantOpen(photocache.UNREADABLE, "a photo file is too big to open")

    def opened() -> Image.Image:
        im = Image.open(io.BytesIO(raw))
        w, h = im.size
        if px is not None:
            # the JPEG is decoded small right away (never under twice the size asked for, so it stays sharp): a
            # fraction of the memory and time. Doubled for a wide photo: draft() goes by both sides
            k = 2 * px / max(w, h, 1)
            if k < 1:
                im.draft("RGB", (max(1, int(w * k)), max(1, int(h * k))))
        elif w * h > PIXELS_MAX:
            im.draft("RGB", (w // 2, h // 2))
        if im.width * im.height > PIXELS_MAX * (1 if im.format == "JPEG" else 0.5):
            raise ValueError("too many pixels")
        return ImageOps.exif_transpose(im).convert("RGB")

    try:
        try:
            im = opened()
        except OSError:                          # cut short (a dead battery, a full card): the part that's there
            with extract._truncated_lock:
                ImageFile.LOAD_TRUNCATED_IMAGES = True
                try:
                    im = opened()
                finally:
                    ImageFile.LOAD_TRUNCATED_IMAGES = False
        if px is not None:
            im.thumbnail((px, px))
        im.info = {}                             # Pillow would write the original's JPEG comment back out
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92 if px is None else 82)
        return buf.getvalue()
    except Exception:
        raise CantOpen(photocache.UNREADABLE, "a photo file couldn't be read as an image") from None


def clean(source, path: str) -> bytes:
    raw = read(source, path)
    with _big:
        return picture(raw, None)


def thumb_name(spec: str, path: str, size: int) -> str:
    """The cache name of a photo's small picture: what it shows, never the id alone (ids are used again after a restore)."""
    return photocache.key(spec, path, size, None, f"whole{THUMB_PX}")


def ahead(con, spec_for, cache: "Cache", most: int = 5000) -> list[tuple[int, str, int, str, int]]:
    """(photo_id, path, size, cache name, storage) of the newest `most` photos without a small picture yet, for the
    background thumbnails (warmup.py). Older ones are made when they're looked at."""
    have, out = cache.names(), []
    for r in con.execute(f"SELECT p.photo_id, p.path, p.size, p.source_id FROM (SELECT photo_id AS id, ts AS at {_FROM} "
                         "ORDER BY ts DESC, photo_id DESC LIMIT ?) g JOIN photos p ON p.photo_id = g.id "
                         "ORDER BY g.at DESC, g.id DESC", (most,)):
        name = thumb_name(spec_for(r["source_id"]), r["path"], r["size"])
        if name not in have:
            out.append((r["photo_id"], r["path"], r["size"], name, r["source_id"]))
    return out


def safe_name(path: str) -> str:
    """The photo's own file name, fit for any computer: no folders, quotes, line breaks or reserved characters."""
    name = parent_and_name(path)[1]
    name = re.sub(r"[^\w .()+-]", "_", name).strip(" .")[-120:].strip(" .")
    stem, dot, ext = name.rpartition(".")
    if not dot or ext.lower() not in ("jpg", "jpeg") or not stem.strip("_ ."):
        return "photo.jpg"
    return name


# --------------------------------------------------------------------------- the small pictures kept
class Cache:
    """Small pictures on the server's data volume: at most `most` bytes, and never the disk's last FREE_MIN."""

    MOST = 500_000_000           # about 30,000 pictures
    KEEP = 0.85                  # emptied down to this part of it, so it isn't done at every picture
    FREE_MIN = 1_000_000_000
    SEEN_EVERY = 86400           # seconds: a picture looked at again is marked as seen at most this often

    def __init__(self, data_dir: Path, most: int | None = None):
        self.data_dir, self.most = Path(data_dir), most or self.MOST
        self.dir = photocache.cache_dir(data_dir) / "gallery"
        self._lock = threading.Lock()
        self._bytes: int | None = None           # None: not counted yet

    def get(self, name: str) -> Path | None:
        f = self.dir / f"{name}.jpg"
        try:
            st = f.stat()
            if st.st_size == 0:                  # the power went while it was written
                return None
            if time.time() - st.st_mtime > self.SEEN_EVERY:
                os.utime(f)
            return f
        except OSError:
            return None

    def _files(self) -> list[tuple[float, int, str]]:
        try:
            with os.scandir(self.dir) as it:
                out = []
                for e in it:
                    try:
                        st = e.stat()
                        out.append((st.st_mtime, st.st_size, e.path))
                    except OSError:
                        continue
                return out
        except OSError:
            return []

    def names(self) -> set[str]:
        return {os.path.basename(p)[:-4] for _, size, p in self._files() if size and p.endswith(".jpg")}

    def room(self) -> bool:
        """Whether the disk has room to keep any: worth asking before a photo is read just to make one."""
        try:
            return shutil.disk_usage(self.data_dir).free >= self.FREE_MIN
        except OSError:
            return False

    def put(self, name: str, data: bytes) -> bool:
        """Keep one. When it can't be (a full disk, the cache just emptied), it's made again next time. True: it's kept."""
        tmp = self.dir / f"{name}.{threading.get_ident()}.part"
        try:
            if not self.dir.parent.is_dir():
                photocache._stamp(self.dir.parent)       # without its version the next start would empty the whole cache
            self.dir.mkdir(parents=True, exist_ok=True)
            if not self.room():
                return False
            tmp.write_bytes(data)
            tmp.replace(self.dir / f"{name}.jpg")
        except OSError:
            tmp.unlink(missing_ok=True)
            return False
        with self._lock:
            self._bytes = sum(x[1] for x in self._files()) if self._bytes is None else self._bytes + len(data)
            if self._bytes > self.most:
                self._shrink()
        return True

    def _shrink(self) -> None:
        files = sorted(self._files())            # counted afresh: a restore may have emptied it meanwhile
        total = sum(x[1] for x in files)
        for _, size, path in files:
            if total <= self.most * self.KEEP:
                break
            try:
                os.unlink(path)
            except OSError:
                continue
            total -= size
        self._bytes = total


# --------------------------------------------------------------------------- several at once, as one zip
NOT_SAVED = "Photos not included.txt"


class _Out(io.RawIOBase):
    """What zipfile writes to: handed on piece by piece, never the whole file."""

    def __init__(self):
        super().__init__()
        self.parts: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:
        self.parts.append(bytes(b))
        return len(b)

    def take(self) -> bytes:
        out, self.parts = b"".join(self.parts), []
        return out


class Zip:
    """A zip of originals, made while it's sent: one photo in memory at a time, stored as they are (a JPEG doesn't get
    smaller). Each name once, whatever the case ("IMG_0001 (2).JPG"). Photos that couldn't be read are listed in a text
    file inside it, so none goes missing without a word."""

    def __init__(self):
        self._out = _Out()
        self._zip = zipfile.ZipFile(self._out, "w", zipfile.ZIP_STORED)
        self._names: set[str] = {NOT_SAVED.lower()}
        self._missed: list[str] = []

    def _name(self, path: str) -> str:
        name = safe_name(path)
        stem, _, ext = name.rpartition(".")
        n = 1
        while name.lower() in self._names:
            n += 1
            name = f"{stem} ({n}).{ext}"
        self._names.add(name.lower())
        return name

    def add(self, path: str, ts: str | None, data: bytes) -> bytes:
        when = db.parse_ts(ts) if db.usable_ts(ts) else None
        info = zipfile.ZipInfo(self._name(path), when.timetuple()[:6] if when and 1980 <= when.year < 2107
                               else (1980, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        self._zip.writestr(info, data)
        return self._out.take()

    def missed(self, name: str, why: str) -> None:
        self._missed.append(f"{name}: {why}")

    def end(self) -> bytes:
        if self._missed:
            n = len(self._missed)
            self._zip.writestr(NOT_SAVED, f"{n} photo{'' if n == 1 else 's'} couldn't be included in this zip:\r\n\r\n"
                               + "\r\n".join(self._missed) + "\r\n")
        self._zip.close()
        return self._out.take()
