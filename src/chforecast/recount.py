"""Recount: re-derive sightings and visits from the stored detections, without running the models again.

Run after MIN_ANIMAL_CONF or REPEAT_FILTER changes (the service does it by itself), after an upgrade that changed
the counting rules, or by hand (`chforecast recount`, or Settings > Advanced > Detection and counting > Recount in the web app).

Safe on a live server: the repeat flags are worked out from a read, then each batch of photos is re-read, compared
and rewritten in one short write transaction (BEGIN IMMEDIATE, so the worker never sees half a batch). Only photos
whose counts actually change are touched. A photo that needs the models again (an animal box at the new
threshold was never classified) is put back in the queue, and the worker reprocesses it.
"""
from __future__ import annotations

import json
from bisect import bisect_right
import logging
from collections import defaultdict
from datetime import datetime, timedelta

from . import db, models, pipeline, repeats
from .config import Settings

log = logging.getLogger(__name__)
RULES_VERSION = 3      # bump when the counting rules change: the service recounts everything once on start
BATCH = 200
ISO = pipeline.ISO


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _targets(con, around) -> list:
    """Done photos to recount: all, or those within the repeat window of any (camera, ts) in around."""
    rows = con.execute("SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND ts IS NOT NULL "
                       "ORDER BY ts, photo_id").fetchall()
    if around is None:
        return rows
    win = timedelta(hours=repeats.WINDOW_HOURS)
    spans = defaultdict(list)
    for cam, ts in sorted(set(around)):
        t = datetime.strptime(ts, ISO)
        lo, hi = (t - win).strftime(ISO), (t + win).strftime(ISO)
        if spans[cam] and lo <= spans[cam][-1][1]:
            spans[cam][-1][1] = max(spans[cam][-1][1], hi)
        else:
            spans[cam].append([lo, hi])
    starts = {cam: [lo for lo, _ in v] for cam, v in spans.items()}

    def inside(r):
        k = bisect_right(starts.get(r["camera"], []), r["ts"]) - 1
        return k >= 0 and r["ts"] <= spans[r["camera"]][k][1]
    return [r for r in rows if inside(r)]


def _immediate(con):
    if con.in_transaction:
        con.commit()
    con.execute("BEGIN IMMEDIATE")


def recount(con, s: Settings, around=None, requeue: bool = True, contain: float | None = models.CONTAIN,
            batch: int = BATCH) -> dict:
    """Re-derive repeat flags, sightings and visits for every done photo (around=None) or for the photos near
    some (camera, ts) pairs (after new photos arrive). Returns what changed."""
    targets = _targets(con, around)
    ids = [r["photo_id"] for r in targets]
    marked = repeats.find(con, s, ids if around is not None else None) if s.repeat_filter else set()
    stats = {"photos": len(ids), "changed": 0, "requeued": 0, "needs_models": 0, "repeat_marked": 0,
             "repeat_set": 0, "repeat_cleared": 0, "copies": 0}
    # 1. repeat flags (a read above, short writes here)
    for part in _chunks(ids, 500):
        q = ",".join("?" * len(part))
        now = {r[0] for r in con.execute(f"SELECT det_id FROM detections WHERE flag = ? AND photo_id IN ({q})",
                                         (repeats.FLAG, *part))}
        cand = {r[0] for r in con.execute(f"SELECT det_id FROM detections WHERE cat = 'animal' AND photo_id IN ({q})",
                                          part)}
        new = marked & cand
        stats["repeat_marked"] += len(new)
        add, drop = sorted(new - now), sorted(now - new)
        if add or drop:
            _immediate(con)
            try:
                con.executemany("UPDATE detections SET flag = ? WHERE det_id = ?", [(repeats.FLAG, d) for d in add])
                con.executemany("UPDATE detections SET flag = NULL WHERE det_id = ?", [(d,) for d in drop])
                con.commit()
            except Exception:
                con.rollback()
                raise
            stats["repeat_set"] += len(add)
            stats["repeat_cleared"] += len(drop)
    # 2. the same photo twice (the same bytes under two names, folders or storages) counts once
    if around is None:
        _immediate(con)
        try:
            stats["copies"] = pipeline.settle_same_content(con, s)
            con.commit()
        except Exception:
            con.rollback()
            raise
        if stats["copies"]:
            targets = _targets(con, around)
            ids = [r["photo_id"] for r in targets]
            stats["photos"] = len(ids)
    # 3. sightings and visits, a batch of photos per transaction; a burst's frames count as one animal
    want = _wanted(con, s, targets, contain)
    for part in _chunks(ids, batch):
        _immediate(con)
        try:
            _recount_batch(con, s, part, requeue, contain, stats, want)
            con.commit()
        except Exception:
            con.rollback()
            raise
    if around is None:
        with con:
            db.set_meta(con, "count_rules", RULES_VERSION)
    with con:
        db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
        db.set_meta(con, "last_recount", json.dumps({"at": db.now_local(s.zone), "full": around is None, **stats}))
    log.info("recount: %s", stats)
    return stats


def _wanted(con, s: Settings, targets, contain) -> dict:
    """{photo id: sighting values} each target photo should have, from its stored boxes, with its burst's frames
    counted together (pipeline.fold_burst). Bursts are made of the target photos with animals (a recount around
    some photos spans hours on each side: a burst lasts seconds to minutes)."""
    raw: dict = {}
    for part in _chunks([r["photo_id"] for r in targets], 500):
        q = ",".join("?" * len(part))
        dets = defaultdict(list)
        for r in con.execute(pipeline.DET_SELECT + f" WHERE d.photo_id IN ({q}) ORDER BY d.det_id", part):
            dets[r["photo_id"]].append(r)
        for pid in part:
            raw[pid] = pipeline.sighting_values(pipeline.labeled_from_rows(dets.get(pid, []), s), contain)
    want = dict(raw)
    gap = timedelta(seconds=pipeline.BURST_SECONDS)
    by_cam = defaultdict(list)
    for r in targets:
        if raw.get(r["photo_id"]):
            by_cam[r["camera"]].append((datetime.strptime(r["ts"], ISO), r["photo_id"]))
    for frames in by_cam.values():
        frames.sort()
        burst, last = [], None
        for t, pid in frames + [(None, None)]:
            if t is None or (last is not None and t - last > gap):
                if len(burst) > 1:
                    want.update(pipeline.fold_burst([(p, raw[p]) for p in burst]))
                burst = []
            if t is not None:
                burst.append(pid)
                last = t
    return want


def _recount_batch(con, s: Settings, part: list, requeue: bool, contain, stats: dict, wanted: dict | None = None):
    q = ",".join("?" * len(part))
    photos = {r["photo_id"]: r for r in con.execute(
        f"SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND photo_id IN ({q})", part)}
    dets, have = defaultdict(list), defaultdict(list)
    for r in con.execute(pipeline.DET_SELECT + f" WHERE d.photo_id IN ({q}) ORDER BY d.det_id", part):
        dets[r["photo_id"]].append(r)
    for r in con.execute(f"SELECT photo_id, label, count, confidence, score, id_source FROM sightings "
                         f"WHERE photo_id IN ({q})", part):
        have[r["photo_id"]].append((r["label"], r["count"], r["confidence"], r["score"], r["id_source"]))
    changed, again = {}, []
    for pid, p in photos.items():
        rows = dets.get(pid, [])
        if pipeline.needs_models(rows, s):
            stats["needs_models"] += 1
            if requeue:
                again.append(pid)
            continue
        labeled = pipeline.labeled_from_rows(rows, s)
        want = pipeline.sighting_values(labeled, contain) if wanted is None or pid not in wanted else wanted[pid]
        if _key(want) != _key(have.get(pid, [])):
            changed[pid] = labeled
    for pid in again:                          # the worker runs the models again (keeping its results until then)
        pipeline.requeue(con, pid)
    stats["requeued"] += len(again)
    if not changed:
        return
    q = ",".join("?" * len(changed))
    vids = {r[0] for r in con.execute(f"SELECT DISTINCT visit_id FROM sightings WHERE photo_id IN ({q}) "
                                      "AND visit_id IS NOT NULL", list(changed))}
    con.execute(f"DELETE FROM sightings WHERE photo_id IN ({q})", list(changed))
    pipeline.regroup(con, vids, s)
    for pid, labeled in changed.items():
        p = photos[pid]
        pipeline.add_sightings(con, pid, datetime.strptime(p["ts"], ISO), p["camera"], bool(p["ir"]), labeled, s,
                               contain)
    stats["changed"] += len(changed)


_key = pipeline.values_key
