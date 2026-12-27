"""Things that stand in a camera's view and keep being taken for animals: a stump, a salt block, a bucket.

When the owner says a box is "Not an animal" (corrections.py, the Teach page), the server remembers that object on
that camera: where its box is, how big, by day or by night, and what it looks like (the box's embedding). Then:

- new photos: a box that is the same thing beyond doubt is flagged OBJECT, so it isn't counted.
- photos already on the server: never cleared without the owner. offer() finds the ones that may show the same thing;
  the owner looks at them and picks which to clear (clear()), and can take it back (undo()).

A real animal must never be hidden, and an animal at a salt block looks a lot like the salt block. Measured on one
season of real photos (about 54,000 boxes), a raccoon beside or on a bucket is up to 0.93 alike with the bucket alone,
more than most photos of the same stump are with each other. So the bar for new photos (LOOKS) is above that, a box closer to an animal the
owner pointed out there is kept, and everything less sure than that is only ever offered. No embedding: never hidden.

The memory of an object ends (end_camera) when the camera is moved or turned: photos that come in later aren't compared
with it. It also runs out by itself when the object hasn't been seen for STALE_DAYS (it was taken away, or the view
changed). The owner can remove an object, which counts its boxes again.

Tables static_objects and static_looks (db.py). A box's flag (detections.flag) is worked out from them (hidden()), by
recount.py around new photos and by settle() after a change here, a few photos per transaction, so nobody waits for it.
Admin only (statics_web.py).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import defaultdict
from datetime import timedelta

import numpy as np

from . import db, pipeline
from .config import Settings

log = logging.getLogger(__name__)
FLAG = "object"            # detections.flag of a box that's a remembered object
# How alike (cosine) with a photo of the object, by the size of the embedding: (new photos left out by themselves, and
# already picked when offered, by day and by night; offered at all). BioCLIP: measured. Dark, grainy night photos all
# look more alike (a raccoon's tail in the dark: 0.944 with bare ground there), so night asks for more. BioCLIP 2 puts any two photos much closer together
# (models.EMBEDDERS) and wasn't measured on this, so nothing is left out by itself with it: only offered.
LOOKS = {512: ((0.94, 0.96), 0.86), 768: ((9.0, 9.0), 0.97)}
UNKNOWN_LOOKS = LOOKS[768]
AUTO_PLACE = 0.6           # new photos: this much the same box (IoU), too
OFFER_PLACE = 0.4
SAME_PLACE = 0.5           # a new mark this close to a remembered object is that object
SAME_BOX = 0.8             # a cleared box found again after its photo was processed again
STALE_DAYS = 30
MAX_OFFER = 60             # photos shown to the owner at once
# The search for more photos of it (offer) is bounded, so it answers in seconds however big the visit and the season:
OFFER_SECONDS = 4.0        # then what was found so far is offered
OFFER_LOOKS = 1000         # photos of the things compared with (the things with the most photos of their own first)
OFFER_LOOKS_EACH = 200     # of one thing
OFFER_BOXES = 20000        # boxes whose look is compared: the ones closest to where the thing is
MAX_CLEAR = 500
PENDING_META = "statics_pending"   # photos whose flags changed and that are still to be counted again
BATCH = 25                 # photos per write transaction
REMEMBER_BATCH = 500       # marks per write transaction
NEARLY = 1e-3              # room for rounding when many are compared at once
NOT_A_THING = ("none", "person", "vehicle", "extra")


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw, ih = min(ax + aw, bx + bw) - max(ax, bx), min(ay + ah, by + bh) - max(ay, by)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    whole = aw * ah + bw * bh - inter
    return inter / whole if whole > 0 else 0.0


def _ious(boxes: np.ndarray, others: np.ndarray) -> np.ndarray:
    """_iou of every one of boxes (n x 4) with every one of others (m x 4): n x m."""
    ax, ay, aw, ah = (boxes[:, i, None] for i in range(4))
    bx, by, bw, bh = (others[None, :, i] for i in range(4))
    iw = np.minimum(ax + aw, bx + bw) - np.maximum(ax, bx)
    ih = np.minimum(ay + ah, by + bh) - np.maximum(ay, by)
    inter = np.where((iw > 0) & (ih > 0), iw * ih, 0.0)
    whole = aw * ah + bw * bh - inter
    return np.divide(inter, whole, out=np.zeros_like(inter), where=whole > 0)


class _Places:
    """The boxes of the remembered objects on one camera, growing: a visit marks thousands at once, and saving it
    can't wait for each to be compared with all the others one by one."""
    def __init__(self):
        self.ids: list[int] = []
        self.at = np.empty((5, 256))             # left, top, right, bottom, area

    def add(self, oid: int, box) -> None:
        n, (x, y, w, h) = len(self.ids), box
        if n == self.at.shape[1]:
            self.at = np.concatenate([self.at, np.empty_like(self.at)], axis=1)
        self.at[:, n] = x, y, x + w, y + h, w * h
        self.ids.append(oid)

    def same(self, box) -> int | None:
        """The object whose box is the closest to this one, if that's close enough to be the same thing (_iou)."""
        if not self.ids:
            return None
        (x, y, w, h), (x0, y0, x1, y1, area) = box, self.at[:, :len(self.ids)]
        inter = np.maximum(np.minimum(x1, x + w) - np.maximum(x0, x), 0.0)
        inter *= np.maximum(np.minimum(y1, y + h) - np.maximum(y0, y), 0.0)
        near = inter / (area + w * h - inter)
        i = int(near.argmax())
        return self.ids[i] if near[i] >= SAME_PLACE else None


def _vec(blob) -> np.ndarray | None:
    """A stored embedding as a unit vector; None when there's none or it's junk."""
    if not blob or len(blob) % 2:
        return None
    v = np.frombuffer(blob, np.float16).astype(np.float32)
    n = float(np.linalg.norm(v))
    return v / n if np.isfinite(n) and n > 0 else None


def _alike(a, b) -> float:
    """How alike two embeddings look (cosine); 0 when they can't be compared (none, or from two models)."""
    return float(a @ b) if a is not None and b is not None and a.shape == b.shape else 0.0


def _bars(v, r) -> tuple[float, float]:
    """(certain, may be) for this box's embedding, by day or by night."""
    sure, offered = LOOKS.get(len(v), UNKNOWN_LOOKS)
    return sure[1 if r["ir"] else 0], offered


def _box(r) -> tuple:
    return (r["x"], r["y"], r["w"], r["h"])


def _ok_box(b) -> bool:
    return all(v is not None and np.isfinite(v) for v in b) and b[2] > 0 and b[3] > 0


# --------------------------------------------------------------------------- remembering
def remember(con, s: Settings) -> list[int]:
    """Bring the memory in line with what the owner has marked: every box that counts as "none" by the owner's word is a
    photo of an object; one the owner took back, or fixed to something else, isn't any more, and an object left without
    any is forgotten. Reads first, writes only what changed, in the caller's transaction if there is one, else
    REMEMBER_BATCH marks at a time. Returns the ids of the objects that got a photo."""
    marks = {r["label_id"]: r for r in con.execute(
        "SELECT u.label_id, u.photo_id, u.vec, u.x, u.y, u.w, u.h, p.camera, p.ts, p.ir FROM user_labels u "
        "JOIN photos p ON p.photo_id = u.photo_id WHERE u.counted = 'none' AND p.camera IS NOT NULL "
        f"AND {db.TS_OK} ORDER BY u.label_id")}
    known = {r[0] for r in con.execute("SELECT label_id FROM static_looks WHERE label_id IS NOT NULL")}
    # a label without its photo (deleted from the storage) still says what the thing looks like
    taken_back = [i for i in known if i not in marks and not con.execute(
        "SELECT 1 FROM user_labels WHERE label_id = ? AND counted = 'none'", (i,)).fetchone()]
    new = [r for i, r in marks.items() if i not in known and _ok_box(_box(r))]
    if not new and not taken_back:
        return []
    got = set()
    with db.transaction(con):
        for i in taken_back:
            con.execute("DELETE FROM static_looks WHERE label_id = ?", (i,))
        con.execute("DELETE FROM static_looks WHERE object_id NOT IN (SELECT object_id FROM static_looks "
                    "WHERE label_id IS NOT NULL)")
        con.execute("DELETE FROM static_objects WHERE object_id NOT IN (SELECT object_id FROM static_looks)")
    for i in range(0, len(new), REMEMBER_BATCH):
        with db.transaction(con):
            got |= _place(con, s, new[i:i + REMEMBER_BATCH])
    return sorted(got)


def _place(con, s: Settings, new: list) -> set[int]:
    """Store these marks as photos of the object at their place, or of a new one. In the caller's transaction."""
    got = set()
    # the page's request and the background threads may both be here: what the other just stored isn't new any more
    ids = [r["label_id"] for r in new]
    known = {r[0] for r in con.execute(
        f"SELECT label_id FROM static_looks WHERE label_id IN ({','.join('?' * len(ids))})", ids)}
    # nor is one the owner took back in the meantime
    marked = {r[0] for r in con.execute(
        f"SELECT label_id FROM user_labels WHERE counted = 'none' AND label_id IN ({','.join('?' * len(ids))})", ids)}
    new = [r for r in new if r["label_id"] in marked - known]
    places = defaultdict(_Places)                # by camera: the boxes still remembered
    for cam in {r["camera"] for r in new}:
        for r in con.execute("SELECT o.object_id, l.x, l.y, l.w, l.h FROM static_objects o JOIN static_looks l "
                             "USING (object_id) WHERE o.camera = ? AND o.ended_at IS NULL AND o.removed_at IS NULL "
                             "ORDER BY l.look_id", (cam,)):
            places[cam].add(r["object_id"], _box(r))
    last = con.execute("SELECT COALESCE(max(photo_id), 0) FROM photos").fetchone()[0]
    for r in new:
        box = _box(r)
        oid = places[r["camera"]].same(box)
        if oid is None:
            oid = con.execute("INSERT INTO static_objects (camera, made_at) VALUES (?, ?)",
                              (r["camera"], db.now_local(s.zone))).lastrowid
        con.execute("INSERT INTO static_looks (object_id, label_id, photo_id, after_photo, ir, ts, x, y, w, h, vec) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (oid, r["label_id"], r["photo_id"], last, int(r["ir"] or 0), r["ts"], *box, r["vec"] or b""))
        places[r["camera"]].add(oid, box)
        got.add(oid)
    return got


def _looks(con, camera=None, object_id=None, live_only=False) -> dict:
    """{object id: [look]} (removed objects left out). A look the owner marked has its embedding from user_labels, which
    follows a change of the embedder (switch.py)."""
    out = defaultdict(list)
    for r in sorted(db.at_once(
            con, "SELECT l.*, o.camera, o.ended_at, o.ended_photo, u.vec AS uvec FROM static_objects o "
            "JOIN static_looks l USING (object_id) LEFT JOIN user_labels u ON u.label_id = l.label_id "
            "WHERE o.removed_at IS NULL AND (? IS NULL OR o.camera = ?) AND (? IS NULL OR o.object_id = ?)",
            (camera, camera, object_id, object_id)), key=lambda r: r["look_id"]):
        if live_only and r["ended_at"]:
            continue
        d = dict(r)
        d["vec"] = _vec(r["uvec"] if r["label_id"] is not None and r["uvec"] else r["vec"])
        out[r["object_id"]].append(d)
    return out


def _near(con, camera: str, things: list, place: float, flag: str | None = None) -> list[list]:
    """For each of things (its looks, and the photo id only later photos are wanted from, or None): the classified
    animal boxes on this camera that lie where one of its looks does (flag: only boxes with this flag). The camera's
    boxes are read once for all of them: a long visit marked "Not an animal" leaves hundreds of things on one camera,
    and reading the whole season again for each took minutes. No embedding is read here."""
    spots = []                                   # each one's reach (left, top, right, bottom, smallest, biggest)
    for looks, _ in things:
        at = np.array([_box(k) for k in looks], float)
        size = at[:, 2] * at[:, 3]
        spots.append((at[:, 0].min(), at[:, 1].min(), (at[:, 0] + at[:, 2]).max(), (at[:, 1] + at[:, 3]).max(),
                      size.min() * place, size.max() / place))
    x0, y0, x1, y1, small, big = (float(f(v)) for f, v in zip((min, min, max, max, min, max), zip(*spots)))
    afters = [a for _, a in things]
    rows = db.at_once(
        con, "SELECT d.det_id, d.photo_id, d.x, d.y, d.w, d.h, d.flag, p.ts, p.ir FROM photos p JOIN detections d ON "
        f"d.photo_id = p.photo_id WHERE p.camera = ? AND p.status = 'done' AND {db.TS_OK} AND d.cat = 'animal' "
        "AND d.label IS NOT NULL AND d.x < ? AND d.x + d.w > ? AND d.y < ? AND d.y + d.h > ? "
        "AND d.w * d.h BETWEEN ? AND ? AND (? IS NULL OR d.flag = ?) AND p.photo_id > ?",
        (camera, x1, x0, y1, y0, small, big, flag, flag, -1 if None in afters else min(afters)))
    rows.sort(key=lambda r: r["det_id"])
    if not rows:
        return [[] for _ in things]
    num = np.array([(r["photo_id"], int(r["ir"] or 0), *_box(r)) for r in rows], float)
    pid, night, x, y, w, h = num.T
    out = []
    for (looks, after), (x0, y0, x1, y1, small, big) in zip(things, spots):
        ok = (x < x1) & (x + w > x0) & (y < y1) & (y + h > y0) & (w * h >= small) & (w * h <= big)
        if after is not None:
            ok &= pid > after
        idx = np.nonzero(ok)[0]
        boxes = sorted({(k["ir"], _box(k)) for k in looks})
        ir, at = np.array([b[0] for b in boxes]), np.array([b[1] for b in boxes], float)
        mine = []
        for i in range(0, len(idx), 500):
            part = idx[i:i + 500]
            mine += part[((_ious(num[part, 2:], at) >= place) & (night[part, None] == ir)).any(1)].tolist()
        out.append([rows[i] for i in mine])
    return out


def _vecs(con, det_ids) -> dict:
    out, ids = {}, list(det_ids)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for r in db.at_once(con, f"SELECT det_id, vec FROM embeddings WHERE det_id IN ({','.join('?' * len(part))})", part):
            out[r["det_id"]] = _vec(r["vec"])
    return out


def _animals(con, camera: str) -> list:
    """(box, by night, embedding) of the boxes on this camera the owner said are an animal."""
    q = ",".join("?" * len(NOT_A_THING))
    return [(_box(r), int(r["ir"] or 0), _vec(r["vec"])) for r in db.at_once(
        con, "SELECT u.x, u.y, u.w, u.h, u.vec, p.ir FROM user_labels u JOIN photos p ON p.photo_id = u.photo_id "
        f"WHERE p.camera = ? AND u.counted IS NOT NULL AND u.counted NOT IN ({q}) AND length(u.vec) > 0",
        (camera, *NOT_A_THING)) if _ok_box(_box(r))]


def _best(r, v, looks, place) -> float:
    return max((_alike(v, k["vec"]) for k in looks if k["ir"] == int(r["ir"] or 0)
                and _iou(_box(k), _box(r)) >= place), default=0.0)


def _like_animal(r, v, animals) -> float:
    return max((_alike(v, av) for box, ir, av in animals if ir == int(r["ir"] or 0)
                and _iou(box, _box(r)) >= OFFER_PLACE), default=0.0)


# --------------------------------------------------------------------------- which boxes don't count
def hidden(con, photo_ids=None) -> set[int]:
    """The det_ids that are a remembered object: the boxes the owner cleared, and in photos added after the owner marked
    it, the boxes that are the same thing beyond doubt. photo_ids: only in these. Reads only."""
    want = None if photo_ids is None else set(photo_ids)
    out: set[int] = set()
    if want is not None and not want:
        return out
    cams = defaultdict(list)                     # camera: (all looks, those with an embedding) of each object
    for looks in _looks(con).values():
        looks = [k for k in looks if _ok_box(_box(k))]
        if not looks:
            continue
        # 1. the boxes the owner cleared: by photo and box, so a photo processed again keeps them
        cleared = defaultdict(list)
        for k in looks:
            if k["label_id"] is None and k["photo_id"] is not None and (want is None or k["photo_id"] in want):
                cleared[k["photo_id"]].append(_box(k))
        ids = list(cleared)
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for r in con.execute("SELECT det_id, photo_id, x, y, w, h FROM detections WHERE cat = 'animal' "
                                 f"AND photo_id IN ({','.join('?' * len(part))})", part):
                if any(_iou(b, _box(r)) >= SAME_BOX for b in cleared[r["photo_id"]]):
                    out.add(r["det_id"])
        if seen := [k for k in looks if k["vec"] is not None]:
            cams[looks[0]["camera"]].append((looks, seen))
    # 2. new photos
    for cam, things in cams.items():
        near = _near(con, cam, [(seen, min(k["after_photo"] for k in seen)) for _, seen in things], AUTO_PLACE)
        animals = _animals(con, cam) if any(near) else []
        for (looks, seen), rows in zip(things, near):
            end = looks[0]["ended_photo"]
            same = _same(con, [r for r in rows if end is None or r["photo_id"] <= end], seen, animals)
            out |= {r["det_id"] for r in _not_stale(same, [k["ts"] for k in looks if db.usable_ts(k["ts"])])
                    if want is None or r["photo_id"] in want}
    return out


def stamp(con) -> tuple:
    """Changes whenever what hidden() goes by does: the objects, their photos and the owner's labels. Cheap to read, so
    a long recount works hidden() out once, and again only if the owner changed something meanwhile."""
    return tuple(tuple(con.execute(q).fetchone()) for q in (
        "SELECT count(*), max(look_id) FROM static_looks",
        "SELECT count(*), max(object_id), count(ended_at), count(removed_at) FROM static_objects",
        "SELECT count(*), max(label_id), max(labeled_at), max(correction_id) FROM user_labels"))


def _same(con, rows: list, seen: list, animals: list) -> list:
    """The boxes that are this thing beyond doubt (LOOKS), and look more like it than like an animal the owner pointed
    out there. Compared all at once first; _best and _like_animal have the last word on the few that come close."""
    out = []
    at, night = np.array([_box(k) for k in seen], float), np.array([k["ir"] for k in seen])
    after = np.array([k["after_photo"] for k in seen])
    for i in range(0, len(rows), 500):
        vecs = _vecs(con, [r["det_id"] for r in rows[i:i + 500]])
        for n in {len(k["vec"]) for k in seen}:      # embeddings of another model can't be compared
            part = [r for r in rows[i:i + 500] if vecs.get(r["det_id"]) is not None and len(vecs[r["det_id"]]) == n]
            if not part:
                continue
            v = np.array([vecs[r["det_id"]] for r in part])
            ir = np.array([int(r["ir"] or 0) for r in part])[:, None]
            here = np.array([_box(r) for r in part], float)
            looks = np.array([k["vec"] if len(k["vec"]) == n else np.zeros(n, np.float32) for k in seen])
            ok = ((ir == night) & (_ious(here, at) >= AUTO_PLACE)
                  & (after < np.array([r["photo_id"] for r in part])[:, None]))
            cos = np.where(ok, v @ looks.T, 0.0)
            top = cos.max(1)
            for j, r in enumerate(part):
                bar = _bars(v[j], r)[0]
                if top[j] < bar - NEARLY:
                    continue
                c = _best(r, v[j], [seen[k] for k in np.nonzero(cos[j] >= top[j] - NEARLY)[0]], AUTO_PLACE)
                if c >= bar and c > _like_animal(r, v[j], animals):
                    out.append(r)
    return out


def _not_stale(rows, times) -> list:
    """The rows no more than STALE_DAYS from the owner's marks, or from one of these rows that is, and so on: once the
    object hasn't been seen for that long, its memory has run out."""
    gap = timedelta(days=STALE_DAYS)
    pts = sorted([(db.parse_ts(t), None) for t in times] + [(db.parse_ts(r["ts"]), r) for r in rows], key=lambda p: p[0])
    ok = {}
    for seq in (pts, pts[::-1]):
        last = None
        for t, r in seq:
            if r is None or (last is not None and abs(t - last) <= gap):
                last = t
                if r is not None:
                    ok[r["det_id"]] = r
    return list(ok.values())


def any_remembered(con) -> bool:
    return con.execute("SELECT 1 FROM static_objects WHERE removed_at IS NULL LIMIT 1").fetchone() is not None


# --------------------------------------------------------------------------- offering, clearing, taking back
def objects_of(con, correction_id: int) -> list[int]:
    return [r[0] for r in con.execute(
        "SELECT DISTINCT l.object_id FROM static_looks l JOIN user_labels u ON u.label_id = l.label_id "
        "JOIN static_objects o ON o.object_id = l.object_id WHERE u.correction_id = ? AND o.removed_at IS NULL "
        "ORDER BY l.object_id", (correction_id,))]


def offer(con, s: Settings, object_ids, stop=lambda: False) -> dict:
    """The boxes that count as an animal now and may be one of these objects, for the owner to look at: {"total",
    "photos": [{"det_id", "photo_id", "object_id", "ts", "sure"}]}, the most alike first, at most MAX_OFFER. sure: as
    alike as a new photo has to be to be left out by itself. Reads only.

    One search per camera for all of them, not one per photo marked, and bounded (OFFER_...): the boxes closest to
    where the things are go first, and after OFFER_SECONDS it offers what it has. What's left out is only not offered.
    stop: nobody waits for the answer any more."""
    until = time.monotonic() + OFFER_SECONDS
    late = lambda: stop() or time.monotonic() > until
    wanted, cams = set(object_ids), defaultdict(list)
    for oid, looks in (_looks(con, object_id=object_ids[0]) if len(wanted) == 1 else _looks(con)).items():
        looks = [k for k in looks if k["vec"] is not None and _ok_box(_box(k))] if oid in wanted else []
        if looks:
            cams[looks[0]["camera"]].append(looks)
    found: list = []
    for cam, things in cams.items():
        found += _search(con, s, cam, things, late)
    found.sort(key=lambda p: (not p[1]["sure"], -p[0], p[1]["det_id"]))
    return {"total": len(found), "photos": [x for _, x in found[:MAX_OFFER]]}


def _some(looks: list, n: int) -> list:
    """At most n of them, spread evenly over the time they were taken."""
    if len(looks) <= n:
        return looks
    looks = sorted(looks, key=lambda k: (k["ts"], k["look_id"]))
    return [looks[int(i)] for i in np.linspace(0, len(looks) - 1, n)]


# the boxes a thing may be: classified, not left out already, not labeled by the owner, within reach of its looks
OFFER_COLS = "d.det_id, d.photo_id, COALESCE(p.ir, 0) AS ir, d.x, d.y, d.w, d.h"
OFFER_FROM = (
    f"FROM photos p JOIN detections d ON d.photo_id = p.photo_id WHERE p.camera = ? AND p.status = 'done' AND {db.TS_OK} "
    "AND d.cat = 'animal' AND d.label IS NOT NULL AND d.flag IS NULL AND d.label_source IS NOT 'user' "
    "AND d.x < ? AND d.x + d.w > ? AND d.y < ? AND d.y + d.h > ? AND d.w * d.h BETWEEN ? AND ?")


def _search(con, s: Settings, camera: str, things: list, late) -> list:
    """offer() on one camera: [(how alike, photo)]. things: the looks of each object there."""
    things = sorted(things, key=len, reverse=True)[:OFFER_LOOKS]
    each = min(OFFER_LOOKS_EACH, max(1, OFFER_LOOKS // len(things)))
    looks = [k for t in things for k in _some(t, each)]
    at = np.array([_box(k) for k in looks], float)
    night = np.array([k["ir"] for k in looks])
    thing = np.array([k["object_id"] for k in looks])
    ended = np.array([np.inf if k["ended_photo"] is None else k["ended_photo"] for k in looks])
    # 1. the boxes at the same place, the newest photos first
    x0, y0, x1, y1 = at[:, 0].min(), at[:, 1].min(), (at[:, 0] + at[:, 2]).max(), (at[:, 1] + at[:, 3]).max()
    area = at[:, 2] * at[:, 3]
    cur = con.execute(f"SELECT {OFFER_COLS} {OFFER_FROM} ORDER BY p.ts DESC", (camera, *map(float, (
        x1, x0, y1, y0, area.min() * OFFER_PLACE, area.max() / OFFER_PLACE))))
    near = []                                    # (how much the same place, the box)
    while not late() and (rows := cur.fetchmany(500)):
        rows = [tuple(r) for r in rows]
        a = np.array(rows, float)
        place = np.where((a[:, 2, None] == night) & (a[:, 1, None] <= ended), _ious(a[:, 3:], at), 0.0).max(1)
        near += [(p, r) for p, r in zip(place.tolist(), rows) if p >= OFFER_PLACE]
    cur.close()
    near = sorted(near, key=lambda n: -n[0])[:OFFER_BOXES]
    # 2. the ones that look like it
    animals = _animals(con, camera)
    sizes = {len(k["vec"]) for k in looks}
    vecs = {n: np.array([k["vec"] if len(k["vec"]) == n else np.zeros(n, np.float32) for k in looks]) for n in sizes}
    alike: dict = {}
    for i in range(0, len(near), 500):
        if late():
            break
        part = [r for _, r in near[i:i + 500]]
        got = _vecs(con, [r[0] for r in part])
        for n in sizes:                          # embeddings of another model can't be compared
            rows = [r for r in part if got.get(r[0]) is not None and len(got[r[0]]) == n]
            if not rows:
                continue
            v, a = np.array([got[r[0]] for r in rows]), np.array(rows, float)
            place = np.where((a[:, 2, None] == night) & (a[:, 1, None] <= ended), _ious(a[:, 3:], at), 0.0)
            cos = v @ vecs[n].T
            c = np.where(place >= OFFER_PLACE, cos, 0.0)
            best = c.argmax(1)
            certain = np.where((place >= AUTO_PLACE) & (thing[best][:, None] == thing), cos, 0.0).max(1)
            for j, r in enumerate(rows):
                if (top := float(c[j, best[j]])) >= _bars(v[j], {"ir": r[2]})[1]:
                    alike[r[0]] = (top, int(thing[best[j]]), float(certain[j]) >= _bars(v[j], {"ir": r[2]})[0], v[j])
    # 3. the ones that count as an animal now, and that the owner said nothing about
    ids, out = list(alike), []
    fixed = _fixed(con, ids)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for r in con.execute("SELECT d.*, p.ts, p.ir FROM detections d JOIN photos p USING (photo_id) WHERE d.det_id IN "
                             f"({','.join('?' * len(part))})", part):
            c, oid, sure, v = alike[r["det_id"]]
            if r["det_id"] not in fixed and _counts(r, s):
                out.append((c, {"det_id": r["det_id"], "photo_id": r["photo_id"], "object_id": oid, "ts": r["ts"],
                                "sure": sure and c > _like_animal(r, v, animals)}))
    return out


class Offers:
    """The search after a fix to "Not an animal", in the background: the fix is saved and answered already, and the page
    asks for this meanwhile (GET /api/v1/objects/offers/{same_id}). Only the newest fix's: another fix ends the search
    for the one before. Kept in memory only, and the search itself only reads."""
    def __init__(self, settings: Settings):
        self.s = settings
        self._lock, self._one = threading.Lock(), threading.Lock()
        self._id: int | None = None
        self._answer: dict = {}

    def cancel(self) -> None:
        with self._lock:
            self._id, self._answer = None, {}

    def start(self, correction_id: int) -> int:
        """Look for more photos of what this fix marked. Returns the id to ask for them with, at once."""
        with self._lock:
            self._id, self._answer = correction_id, {"state": "working"}
        threading.Thread(target=self._run, args=(correction_id,), name="same-thing", daemon=True).start()
        return correction_id

    def get(self, same_id: int) -> dict:
        """{"state": "working"}, {"state": "ready", "same": offer()} or {"state": "none"} (nothing found, or not the
        newest fix)."""
        with self._lock:
            return dict(self._answer) if same_id == self._id else {"state": "none"}

    def _run(self, cid: int) -> None:
        answer = {"state": "none"}
        gone = lambda: self._id != cid
        try:
            with self._one:                      # one search at a time: the one before stops by itself
                if not gone():
                    con = db.connect(self.s.db_path)
                    try:
                        remember(con, self.s)    # a big visit's fix leaves this to the background (corrections._apply)
                        same = offer(con, self.s, objects_of(con, cid), gone)
                    finally:
                        con.close()
                    if same["total"]:
                        answer = {"state": "ready", "same": same}
        except Exception:
            log.exception("looking for more photos of the same thing")
        with self._lock:
            if self._id == cid:
                self._answer = answer


def _counts(r, s: Settings) -> bool:
    """Whether a stored box counts as an animal by the model's word (pipeline.labeled_from_rows)."""
    if r["label_source"] == "user":
        return False
    lab = pipeline.labeled_from_rows([r], s)[0][1]
    return lab is not None and lab[0] != "none"


def _fixed(con, det_ids) -> set[int]:
    out: set[int] = set()
    for i in range(0, len(det_ids), 500):
        part = det_ids[i:i + 500]
        out |= {r[0] for r in con.execute("SELECT det_id FROM user_labels WHERE counted IS NOT NULL AND det_id IN "
                                          f"({','.join('?' * len(part))})", part)}
    return out


def clear(con, s: Settings, object_id: int, det_ids) -> dict:
    """The owner looked at these boxes: they are the object. They stop counting (settle()), and help to know it again.
    Returns {"batch" (for undo), "photos"}. LookupError: no such object, or nothing left to clear."""
    ids = sorted({int(d) for d in det_ids})
    if len(ids) > MAX_CLEAR:
        raise ValueError(f"at most {MAX_CLEAR} photos at a time")
    o = con.execute("SELECT camera FROM static_objects WHERE object_id = ? AND removed_at IS NULL", (object_id,)).fetchone()
    if o is None:
        raise LookupError("that object isn't remembered any more")
    with db.transaction(con):
        rows = con.execute(
            "SELECT d.det_id, d.photo_id, d.x, d.y, d.w, d.h, p.ts, p.ir, e.vec FROM detections d JOIN photos p USING "
            "(photo_id) JOIN embeddings e USING (det_id) WHERE d.cat = 'animal' AND p.status = 'done' AND p.camera = ? "
            f"AND d.flag IS NULL AND {db.TS_OK} AND d.det_id IN ({','.join('?' * len(ids))}) AND NOT EXISTS "
            "(SELECT 1 FROM user_labels u WHERE u.det_id = d.det_id AND u.counted IS NOT NULL)", (o[0], *ids)).fetchall()
        places = [_box(r) for r in con.execute("SELECT x, y, w, h FROM static_looks WHERE object_id = ?", (object_id,))]
        rows = [r for r in rows if _ok_box(_box(r)) and any(_iou(b, _box(r)) >= OFFER_PLACE for b in places)]
        if not rows:
            raise LookupError("nothing left to clear: these photos have changed meanwhile")
        batch = con.execute("SELECT COALESCE(max(batch), 0) + 1 FROM static_looks").fetchone()[0]
        last = con.execute("SELECT max(photo_id) FROM photos").fetchone()[0]
        con.executemany("INSERT INTO static_looks (object_id, batch, photo_id, after_photo, ir, ts, x, y, w, h, vec) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [(object_id, batch, r["photo_id"], last, int(r["ir"] or 0), r["ts"], *_box(r), r["vec"])
                         for r in rows])
    return {"batch": batch, "photos": len({r["photo_id"] for r in rows})}


def undo(con, batch: int) -> int:
    """Take back one clear(): its photos count as before. LookupError: no such one, or taken back already."""
    with db.transaction(con):
        n = con.execute("DELETE FROM static_looks WHERE batch = ? AND label_id IS NULL", (batch,)).rowcount
    if not n:
        raise LookupError("that was taken back already")
    return n


def remove(con, s: Settings, object_id: int) -> None:
    """Forget an object: every box it hid counts again. The owner's own "Not an animal" marks stay as they are."""
    with db.transaction(con):
        n = con.execute("UPDATE static_objects SET removed_at = ? WHERE object_id = ? AND removed_at IS NULL",
                        (db.now_local(s.zone), object_id)).rowcount
    if not n:
        raise LookupError("that object isn't remembered any more")


def end_camera(con, s: Settings, camera: str) -> int:
    """The camera was moved or turned: photos added from now on aren't compared with what it saw before. What is left
    out already stays left out. In the caller's transaction, if there is one. Returns how many objects ended."""
    sql = ("UPDATE static_objects SET ended_at = ?, ended_photo = (SELECT COALESCE(max(photo_id), 0) FROM photos) "
           "WHERE camera = ? AND ended_at IS NULL AND removed_at IS NULL")
    args = (db.now_local(s.zone), camera)
    with db.transaction(con):
        return con.execute(sql, args).rowcount


def view_changed(before, after) -> bool:
    """Whether a camera's place or direction really changed. Setting one for the first time only says where the camera
    already was; a few steps on the map (about 5 m) only corrects it."""
    def known(k):
        return before[k] is not None and after[k] is not None
    if known("facing") and before["facing"] % 360 != after["facing"] % 360:
        return True
    if known("fov") and before["fov"] != after["fov"]:
        return True
    return known("lat") and known("lon") and (abs(before["lat"] - after["lat"]) > 5e-5
                                              or abs(before["lon"] - after["lon"]) > 5e-5)


# --------------------------------------------------------------------------- the slow part, in the background
def _pending(con) -> list[int]:
    try:
        v = json.loads(db.get_meta(con, PENDING_META) or "[]")
        return [int(x) for x in v] if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def settle(con, s: Settings, stop=lambda: False) -> int:
    """Make the boxes' flags what hidden() says, then count the photos that changed again, BATCH photos per
    transaction, so a fix the owner makes meanwhile never waits. The photos still to count are kept in meta with the
    flags, so a restart goes on where it stopped. Returns how many photos were counted again."""
    from . import corrections, recount    # recount.py reads the flags from here
    want = hidden(con)
    have = {r[0]: r[1] for r in con.execute("SELECT det_id, photo_id FROM detections WHERE flag = ?", (FLAG,))}
    ids = sorted(want - have.keys())
    photo = dict(have)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        photo.update((r[0], r[1]) for r in con.execute(
            f"SELECT det_id, photo_id FROM detections WHERE det_id IN ({','.join('?' * len(part))})", part))
    change = sorted((want ^ have.keys()) & photo.keys(), key=lambda d: (photo[d], d))
    for i in range(0, len(change), 200):
        if stop():
            return 0
        part = change[i:i + 200]
        with recount._write(con):
            con.executemany("UPDATE detections SET flag = ? WHERE det_id = ?", [(FLAG, d) for d in part if d in want])
            con.executemany("UPDATE detections SET flag = NULL WHERE det_id = ? AND flag = ?",
                            [(d, FLAG) for d in part if d not in want])
            db.set_meta(con, PENDING_META, json.dumps(sorted({*_pending(con), *(photo[d] for d in part)})))
    n = 0
    while not stop():
        part = _pending(con)[:BATCH]
        if not part:
            break
        with recount._write(con):             # a batch: the owner's own writes go first (db.py)
            corrections.recount_around(con, s, part)
            db.set_meta(con, PENDING_META, json.dumps([p for p in _pending(con) if p not in set(part)]))
        n += len(part)
    if n:
        log.info("remembered objects: %d boxes changed, %d photos counted again", len(change), n)
    return n


# --------------------------------------------------------------------------- the list in Settings
def _more(con, s: Settings, camera: str, things: list, late) -> dict[int, int]:
    """{object id: how many boxes offer() would find for it alone}, for the things (their looks) on one camera, from one
    pass over the camera's boxes, the newest photos first. Bounded like offer()."""
    looks = [k for t in things for k in _some(t, OFFER_LOOKS_EACH)]
    thing = np.array([k["object_id"] for k in looks])
    order = np.argsort(thing, kind="stable")     # each thing's looks beside each other
    looks, thing = [looks[i] for i in order], thing[order]
    oids, first = np.unique(thing, return_index=True)
    at, night = np.array([_box(k) for k in looks], float), np.array([k["ir"] for k in looks])
    ended = np.array([np.inf if k["ended_photo"] is None else k["ended_photo"] for k in looks])
    sizes = {len(k["vec"]) for k in looks}
    vecs = {n: np.array([k["vec"] if len(k["vec"]) == n else np.zeros(n, np.float32) for k in looks]) for n in sizes}
    x0, y0, x1, y1 = at[:, 0].min(), at[:, 1].min(), (at[:, 0] + at[:, 2]).max(), (at[:, 1] + at[:, 3]).max()
    area = at[:, 2] * at[:, 3]
    boxes = db.at_once(con, f"SELECT {OFFER_COLS}, p.ts {OFFER_FROM}", (camera, *map(float, (
        x1, x0, y1, y0, area.min() * OFFER_PLACE, area.max() / OFFER_PLACE))))
    boxes = [tuple(r.values())[:7] for r in sorted(boxes, key=lambda r: r["ts"], reverse=True)]
    found: list = [[] for _ in oids]             # each one's boxes at its place: (how much so, looks like it, the box)
    for i in range(0, len(boxes), 500):
        if late():
            break
        rows = boxes[i:i + 500]
        a = np.array(rows, float)
        place = np.where((a[:, 2, None] == night) & (a[:, 1, None] <= ended), _ious(a[:, 3:], at), 0.0)
        near = np.maximum.reduceat(place, first, axis=1)
        some = np.nonzero((near >= OFFER_PLACE).any(1))[0]
        if not len(some):
            continue
        got, alike = _vecs(con, [rows[i][0] for i in some]), np.zeros((len(rows), len(oids)), bool)
        for n in sizes:                          # embeddings of another model can't be compared
            of = [i for i in some if got.get(rows[i][0]) is not None and len(got[rows[i][0]]) == n]
            if of:
                v = np.array([got[rows[i][0]] for i in of])
                cos = np.maximum.reduceat(np.where(place[of] >= OFFER_PLACE, v @ vecs[n].T, 0.0), first, axis=1)
                alike[of] = cos >= LOOKS.get(n, UNKNOWN_LOOKS)[1]
        for k in np.nonzero((near >= OFFER_PLACE).any(0))[0]:
            of = np.nonzero(near[:, k] >= OFFER_PLACE)[0]
            found[k].append(np.column_stack((near[of, k], alike[of, k], a[of, 0])))
    hits = {}
    for oid, parts in zip(oids.tolist(), found):
        if parts:
            f = np.concatenate(parts)
            f = f[np.argsort(-f[:, 0], kind="stable")][:OFFER_BOXES]
            hits[oid] = f[f[:, 1] > 0, 2].astype(int).tolist()
    # the ones that count as an animal now, and that the owner said nothing about
    ids = sorted({d for v in hits.values() for d in v})
    good, fixed = set(), _fixed(con, ids)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        good |= {r["det_id"] for r in db.at_once(
            con, f"SELECT * FROM detections WHERE det_id IN ({','.join('?' * len(part))})", part)
            if r["det_id"] not in fixed and _counts(r, s)}
    return {oid: sum(d in good for d in v) for oid, v in hits.items()}


def listing(con, s: Settings) -> list[dict]:
    """The remembered objects, by camera: [{"camera", "name", "objects": [{"object_id", "det_id" (a box to show; null:
    its photo is gone), "photo_id", "since", "last", "marked", "left_out" (photos), "more" (photos that may show it
    too), "night", "ended_at"}]}]."""
    names = {r[0]: r[1] for r in con.execute("SELECT camera, name FROM cameras")}
    cams, there, left_out, more = defaultdict(list), defaultdict(list), {}, {}
    objects, until = _looks(con), time.monotonic() + OFFER_SECONDS
    for oid, looks in objects.items():
        if ok := [k for k in looks if _ok_box(_box(k))]:
            there[looks[0]["camera"]].append((oid, ok))
    for cam, things in there.items():
        left_out.update(zip((oid for oid, _ in things), _near(con, cam, [(ok, None) for _, ok in things], AUTO_PLACE,
                                                              FLAG)))
        if seen := [v for _, ok in things if (v := [k for k in ok if k["vec"] is not None])]:
            more.update(_more(con, s, cam, seen, lambda: time.monotonic() > until))
    for oid, looks in objects.items():
        k0, marks = looks[0], [k for k in looks if k["label_id"] is not None]
        boxes = left_out.get(oid, [])
        show = next(((k["photo_id"], d[0]) for k in reversed(marks) if k["photo_id"] is not None for d in [con.execute(
            "SELECT det_id FROM user_labels WHERE label_id = ? AND det_id IS NOT NULL", (k["label_id"],)).fetchone()] if d),
            (None, None))
        times = [k["ts"] for k in looks if db.usable_ts(k["ts"])] + [r["ts"] for r in boxes]
        cams[k0["camera"]].append({
            "object_id": oid, "photo_id": show[0], "det_id": show[1], "since": min(times, default=None),
            "last": max(times, default=None), "marked": len({k["photo_id"] for k in marks}),
            "left_out": len({r["photo_id"] for r in boxes}),
            "more": more.get(oid, 0), "night": all(k["ir"] for k in looks),
            "ended_at": k0["ended_at"]})
    return [{"camera": c, "name": names.get(c, c), "objects": sorted(v, key=lambda o: (o["ended_at"] is not None,
             -(o["left_out"] + o["marked"]), o["object_id"]))}
            for c, v in sorted(cams.items(), key=lambda kv: names.get(kv[0], kv[0]).lower())]
