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
Boxes the detector is very sure of (conf >= MAX_CONF) are never marked: a static object rarely scores that high,
an animal often does. Marked boxes keep their row (detections.flag = 'repeat') and are just not counted.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime

import numpy as np

from .config import Settings

FLAG = "repeat"
WINDOW_HOURS = 72
IOU = 0.5
SHARE = 0.5
MIN_PHOTOS = 10
MIN_DAYS = 3
MAX_CONF = 0.9


def _iou(boxes: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """IoU of every box in boxes [k, 4] with every box in ref [m, 4] (x, y, w, h): [k, m]."""
    bx, by, bw, bh = (boxes[:, i:i + 1] for i in range(4))
    rx, ry, rw, rh = (ref[None, :, i] for i in range(4))
    iw = np.clip(np.minimum(bx + bw, rx + rw) - np.maximum(bx, rx), 0, None)
    ih = np.clip(np.minimum(by + bh, ry + rh) - np.maximum(by, ry), 0, None)
    inter = iw * ih
    return inter / (bw * bh + rw * rh - inter + 1e-9)


def find(con, s: Settings, photo_ids=None) -> set[int]:
    """The det_ids of repeat boxes among the classified animal boxes of photo_ids (None: every photo). Reads only;
    the caller writes the flags (recount.recount)."""
    want = None if photo_ids is None else set(photo_ids)
    photos = con.execute("SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                         "ORDER BY camera, ts, photo_id").fetchall()
    boxes = defaultdict(list)
    for r in con.execute("SELECT photo_id, det_id, x, y, w, h, conf, label FROM detections WHERE cat = 'animal'"):
        boxes[r[0]].append(r)
    gap = s.visit_gap_minutes * 60
    window = WINDOW_HOURS * 3600
    out: set[int] = set()
    by_cam = defaultdict(list)
    for p in photos:
        by_cam[p["camera"]].append(p)
    for ps in by_cam.values():
        if want is not None and not any(p["photo_id"] in want for p in ps):
            continue
        t = [datetime.strptime(p["ts"], "%Y-%m-%dT%H:%M:%S").timestamp() for p in ps]
        ir = np.array([int(p["ir"] or 0) for p in ps])
        day = np.array([int(p["ts"][:10].replace("-", "")) for p in ps])
        burst = np.zeros(len(ps), int)
        for i in range(1, len(ps)):
            burst[i] = burst[i - 1] + (t[i] - t[i - 1] > gap)
        owner, xywh, first = [], [], [0]
        for i, p in enumerate(ps):
            for b in boxes.get(p["photo_id"], []):
                owner.append(i)
                xywh.append((b["x"], b["y"], b["w"], b["h"]))
            first.append(len(owner))           # boxes of photo i: first[i]:first[i+1]
        if not owner:
            continue
        owner_a, xywh_a = np.array(owner), np.array(xywh, float)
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
            hits = _iou(np.array([(b["x"], b["y"], b["w"], b["h"]) for b in cands], float), xywh_a[sl]) >= IOU
            own = owner_a[sl]
            for b, row in zip(cands, hits):
                hit = np.unique(own[row & ok[own]])
                if len(hit) >= SHARE * len(ref) and len(set(day[hit].tolist())) >= MIN_DAYS:
                    out.add(b["det_id"])
    return out
