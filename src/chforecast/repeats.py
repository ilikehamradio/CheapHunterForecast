"""Repeat-detection filter: static false triggers that a camera sees again and again (a bucket, a stump, a stick at
the frame edge), in the spirit of MegaDetector's repeat-detection elimination.

MegaDetector's tool looks for near-identical boxes across many photos. On the validation archive that finds real
animals instead: deer feeding at a feeder stand in the same spot, so their boxes repeat far more than the static
objects, whose boxes jitter (the detector catches a bucket in some frames and not others, at slightly different
sizes). What tells a static object apart is that it is part of the scenery: the detector puts a box on that spot
in most photos the camera takes around then, on several days. An animal, even one that beds in the same place,
is only there for its own visit.

So a classified animal box is a repeat when, among the camera's other photos within WINDOW_HOURS of it (same
day/night mode, outside the box's own burst of photos, so an animal bedded for hours can't vouch for itself):
  - there are at least MIN_PHOTOS of them,
  - at least SHARE of them hold an animal box (any stored score) overlapping it by IoU >= IOU,
  - and those photos fall on at least MIN_DAYS different days.

Many static objects are boxed in fewer photos than that: the light has to be right for a stump to look like an animal. A
box in the same place in WEAK_SHARE of the photos is a repeat too, if the detector was mostly unsure there (the
median score of those boxes under WEAK_CONF: at a feeder it's sure) and the box looks the same (embeddings alike by
SAME_LOOK or more, by night SAME_LOOK_NIGHT) as one there on at least LOOK_DAYS other days. All of it is needed: on real photos a raccoon beside a
bucket repeats in the bucket's place, but doesn't look like it day after day.

Boxes the detector is very sure of (conf >= MAX_CONF) are never marked: a static object rarely scores that high,
an animal often does. Marked boxes keep their row (detections.flag = 'repeat') and are just not counted.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import timedelta

import numpy as np

from . import db
from .config import Settings

FLAG = "repeat"
WINDOW_HOURS = 72
IOU = 0.5
SHARE = 0.5
MIN_PHOTOS = 10
MIN_DAYS = 3
MAX_CONF = 0.9
WEAK_SHARE = 0.15
WEAK_CONF = 0.5
SAME_LOOK, SAME_LOOK_NIGHT = 0.93, 0.95      # dark, grainy photos all look more alike
LOOK_SIZE = 512       # BioCLIP's embeddings only: BioCLIP 2's are all much closer together
LOOK_IOU = 0.6
LOOK_DAYS = 2
READ_PHOTOS = 20000   # photos whose boxes are read in one step
BOXES = "SELECT photo_id, det_id, x, y, w, h, conf, label FROM detections WHERE cat = 'animal' "


def _iou(boxes: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """IoU of every box in boxes [k, 4] with every box in ref [m, 4] (x, y, w, h): [k, m]."""
    bx, by, bw, bh = (boxes[:, i:i + 1] for i in range(4))
    rx, ry, rw, rh = (ref[None, :, i] for i in range(4))
    iw = np.clip(np.minimum(bx + bw, rx + rw) - np.maximum(bx, rx), 0, None)
    ih = np.clip(np.minimum(by + bh, ry + rh) - np.maximum(by, ry), 0, None)
    inter = iw * ih
    return inter / (bw * bh + rw * rh - inter + 1e-9)


def _near(con, want: set, window: float) -> list:
    """The done photos of the cameras of the photos in want, from WINDOW_HOURS before the first of them to
    WINDOW_HOURS after the last (each camera on its own), ordered by camera, time and id: every photo find() can
    compare them with. A burst is told by the gaps between photos next to each other, all inside that span, so
    the result is the same as from every photo (a "Wrong animal?" reads hours of photos, not the whole season)."""
    span: dict = {}
    ids = sorted(want)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for cam, lo, hi in con.execute(
                f"SELECT camera, min(ts), max(ts) FROM photos WHERE status = 'done' AND {db.TS_OK} "
                f"AND photo_id IN ({','.join('?' * len(part))}) GROUP BY camera", part):
            a, b = span.get(cam, (lo, hi))
            span[cam] = (min(a, lo), max(b, hi))
    out = []
    for cam in sorted(span, key=lambda c: (c is not None, c or "")):
        lo, hi = span[cam]
        w = timedelta(seconds=window)
        # one second more on each side: find() compares Unix times, which can differ from the wall clock by
        # a DST hour; the bisect there takes the exact window from what's read
        lo = (db.parse_ts(lo) - w - timedelta(hours=1, seconds=1)).isoformat()
        hi = (db.parse_ts(hi) + w + timedelta(hours=1, seconds=1)).isoformat()
        out += sorted(db.at_once(con, "SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND " + db.TS_OK
                                 + " AND camera IS ? AND ts BETWEEN ? AND ?", (cam, lo, hi)),
                      key=lambda r: (r["ts"], r["photo_id"]))
    return out


def _same_look(con, cache: dict, det: int, others: list, sim: float) -> set[int]:
    """Which of the others look the same as det, from the stored embeddings (none stored: not one of them)."""
    need = [d for d in {det, *others} if d not in cache]
    for i in range(0, len(need), 500):
        part = need[i:i + 500]
        cache.update(dict.fromkeys(part))
        for r in db.at_once(con, f"SELECT det_id, vec FROM embeddings WHERE det_id IN ({','.join('?' * len(part))})", part):
            b = r["vec"]
            v = np.frombuffer(b, np.float16).astype(np.float32) if len(b) % 2 == 0 else np.zeros(0)
            n = float(np.linalg.norm(v))
            cache[r["det_id"]] = v / n if np.isfinite(n) and n > 0 else None
    a = cache[det]
    if a is None or len(a) != LOOK_SIZE:
        return set()
    return {d for d in others if (b := cache[d]) is not None and b.shape == a.shape and float(a @ b) >= sim}


def find(con, s: Settings, photo_ids=None) -> set[int]:
    """The det_ids of repeat boxes among the classified animal boxes of photo_ids (None: every photo). Reads only;
    the caller writes the flags (recount.recount)."""
    want = None if photo_ids is None else set(photo_ids)
    gap = s.visit_gap_minutes * 60
    window = WINDOW_HOURS * 3600
    boxes = defaultdict(list)
    if want is None:
        # read in one step each (db.at_once), so a whole recount doesn't wait for a busy thread after every row
        photos = sorted(db.at_once(con, "SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND " + db.TS_OK),
                        key=lambda r: (r["camera"] is not None, r["camera"] or "", r["ts"], r["photo_id"]))
        last = con.execute("SELECT COALESCE(max(photo_id), 0) FROM photos").fetchone()[0]
        for lo in range(0, last + 1, READ_PHOTOS):
            for r in sorted(db.at_once(con, BOXES + "AND photo_id BETWEEN ? AND ?", (lo, lo + READ_PHOTOS - 1)),
                            key=lambda r: r["det_id"]):
                boxes[r["photo_id"]].append(r)
    else:
        photos = _near(con, want, window)
        ids = [p["photo_id"] for p in photos]
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for r in sorted(db.at_once(con, BOXES + f"AND photo_id IN ({','.join('?' * len(part))})", part),
                            key=lambda r: r["det_id"]):
                boxes[r["photo_id"]].append(r)
    out: set[int] = set()
    by_cam = defaultdict(list)
    for p in photos:
        by_cam[p["camera"]].append(p)
    for ps in by_cam.values():
        if want is not None and not any(p["photo_id"] in want for p in ps):
            continue
        t = [db.parse_ts(p["ts"]).timestamp() for p in ps]
        ir = np.array([int(p["ir"] or 0) for p in ps])
        day = np.array([int(p["ts"][:10].replace("-", "")) for p in ps])
        burst = np.zeros(len(ps), int)
        for i in range(1, len(ps)):
            burst[i] = burst[i - 1] + (t[i] - t[i - 1] > gap)
        owner, xywh, conf, det, first, look = [], [], [], [], [0], {}
        for i, p in enumerate(ps):
            for b in boxes.get(p["photo_id"], []):
                owner.append(i)
                xywh.append((b["x"], b["y"], b["w"], b["h"]))
                conf.append(b["conf"])
                det.append(b["det_id"])
            first.append(len(owner))           # boxes of photo i: first[i]:first[i+1]
        if not owner:
            continue
        owner_a, xywh_a, conf_a, det_a = np.array(owner), np.array(xywh, float), np.array(conf, float), np.array(det)
        for i, p in enumerate(ps):
            if want is not None and p["photo_id"] not in want:
                continue
            cands = [b for b in boxes.get(p["photo_id"], []) if b["label"] is not None and b["conf"] < MAX_CONF]
            if not cands:
                continue
            lo, hi = bisect_left(t, t[i] - window), bisect_right(t, t[i] + window)
            idx = np.arange(lo, hi)
            ref = idx[(ir[lo:hi] == ir[i]) & (burst[lo:hi] != burst[i])]
            if len(ref) < MIN_PHOTOS:
                continue
            ok = np.zeros(len(ps), bool)
            ok[ref] = True
            sl = slice(first[lo], first[hi])
            near = _iou(np.array([(b["x"], b["y"], b["w"], b["h"]) for b in cands], float), xywh_a[sl])
            own = owner_a[sl]
            for b, row in zip(cands, near):
                there = (row >= IOU) & ok[own]
                hit = np.unique(own[there])
                if len(set(day[hit].tolist())) < MIN_DAYS or len(hit) < WEAK_SHARE * len(ref):
                    continue
                if len(hit) >= SHARE * len(ref):
                    out.add(b["det_id"])
                elif np.median(conf_a[sl][there]) < WEAK_CONF:
                    alike = there & (row >= LOOK_IOU) & (day[own] != day[i])
                    who = {int(d): int(day[o]) for d, o in zip(det_a[sl][alike], own[alike])}
                    same = _same_look(con, look, b["det_id"], list(who),
                                      SAME_LOOK_NIGHT if ir[i] else SAME_LOOK)
                    if len({who[d] for d in same}) >= LOOK_DAYS:
                        out.add(b["det_id"])
    return out
