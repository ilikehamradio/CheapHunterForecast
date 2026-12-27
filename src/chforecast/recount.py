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
import logging
from collections import defaultdict
from contextlib import contextmanager
from datetime import timedelta

from . import db, models, pipeline, repeats, statics
from .config import Settings

log = logging.getLogger(__name__)
RULES_VERSION = 5      # bump when the counting rules change: the service recounts everything once on start
BATCH = 40             # photos per write transaction: about 0.1 s, so an owner's change in between waits no longer
ISO = pipeline.ISO


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _targets(con, around) -> list:
    """Done photos to recount: all, or those within the repeat window of any (camera, ts) in around."""
    if around is None:
        return sorted(db.at_once(con, "SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND " + db.TS_OK),
                      key=lambda r: (r["ts"], r["photo_id"]))
    win = timedelta(hours=repeats.WINDOW_HOURS)
    spans = defaultdict(list)
    for cam, ts in sorted({x for x in around if db.usable_ts(x[1])}, key=lambda x: (x[0] or "", x[1])):
        t = db.parse_ts(ts)
        lo, hi = (t - win).strftime(ISO), (t + win).strftime(ISO)
        if spans[cam] and lo <= spans[cam][-1][1]:
            spans[cam][-1][1] = max(spans[cam][-1][1], hi)
        else:
            spans[cam].append([lo, hi])
    # each span read by itself (index photos_camera), not every photo of the season filtered here
    rows = [r for cam, v in spans.items() for lo, hi in v for r in con.execute(
        "SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND " + db.TS_OK + " AND camera IS ? "
        "AND ts BETWEEN ? AND ?", (cam, lo, hi))]
    return sorted(rows, key=lambda r: (r["ts"], r["photo_id"]))


@contextmanager
def _write(con):
    """One batch's transaction."""
    _immediate(con)
    try:
        yield
        con.commit()
    except Exception:
        con.rollback()
        raise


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
    # 1. flags: repeats, and the things the owner said are no animals (a read, then short writes)
    things, seen = set(), None                   # statics.hidden, worked out again only when the owner changed it
    for part in _chunks(ids, 500):
        if (mark := statics.stamp(con)) != seen:
            things, seen = statics.hidden(con, None if around is None else ids), mark
        q = ",".join("?" * len(part))
        now, cand = {}, set()
        for r in db.at_once(con, f"SELECT det_id, flag, cat FROM detections WHERE photo_id IN ({q})", part):
            if r["flag"] is not None:
                now[r["det_id"]] = r["flag"]
            if r["cat"] == "animal":
                cand.add(r["det_id"])
        want = {d: repeats.FLAG for d in marked & cand}
        want.update((d, statics.FLAG) for d in things & cand)
        stats["repeat_marked"] += sum(f == repeats.FLAG for f in want.values())
        change = [(want.get(d), d) for d in sorted(want.keys() | now.keys()) if want.get(d) != now.get(d)]
        add = [d for f, d in change if f == repeats.FLAG]
        drop = [d for f, d in change if now.get(d) == repeats.FLAG]
        if change:
            with _write(con):
                con.executemany("UPDATE detections SET flag = ? WHERE det_id = ?", change)
            stats["repeat_set"] += len(add)
            stats["repeat_cleared"] += len(drop)
    # 2. the same photo twice (the same bytes under two names, folders or storages) counts once
    if around is None:
        with _write(con):
            stats["copies"] = pipeline.settle_same_content(con, s)
        if stats["copies"]:
            targets = _targets(con, around)
            ids = [r["photo_id"] for r in targets]
            stats["photos"] = len(ids)
    # 3. sightings and visits, a batch of photos per transaction; a burst's frames count as one animal
    want = _wanted(con, s, targets, contain)
    for part in _chunks(ids, batch):
        with _write(con):
            _recount_batch(con, s, part, requeue, contain, stats, want)
    with db.transaction(con):
        if around is None:
            db.set_meta(con, "count_rules", RULES_VERSION)
        db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
        db.set_meta(con, "last_recount", json.dumps({"at": db.now_local(s.zone), "full": around is None, **stats}))
    log.info("recount: %s", stats)
    return stats


def recount_labels(con, s: Settings, photo_ids, contain: float | None = models.CONTAIN) -> int:
    """After the owner's label changed on boxes of these photos: their sightings and visits, and those of the bursts
    they're in, inside the caller's transaction. Nothing else can change: repeat flags look at where boxes are, not at
    what they're labeled. The same result as recount(around these photos) for a fraction of the work, so a "Wrong
    animal?" fix is saved at once, counts included. Returns how many photos' counts changed."""
    ids, near = list(photo_ids), {}
    gap = timedelta(seconds=pipeline.BURST_SECONDS)
    spots = defaultdict(set)
    for part in _chunks(ids, 500):
        for r in db.at_once(con, f"SELECT photo_id, camera, ts FROM photos WHERE +status = 'done' AND {db.TS_OK} AND "
                                 f"photo_id IN ({','.join('?' * len(part))})", part):
            spots[r["camera"]].add(r["ts"])
    for cam, times in spots.items():
        done = None                              # everything up to here on this camera is read already
        for ts in sorted(times):
            if done is not None and ts <= done:
                continue
            for r in _run_of(con, cam, ts, gap):
                near[r["photo_id"]] = r
                done = max(done or r["ts"], r["ts"])
    targets = sorted(near.values(), key=lambda r: (r["ts"], r["photo_id"]))
    want, have = _wanted(con, s, targets, contain), defaultdict(list)
    for part in _chunks(list(near), 500):
        for r in db.at_once(con, "SELECT photo_id, label, count, confidence, score, id_source FROM sightings WHERE "
                                 f"photo_id IN ({','.join('?' * len(part))})", part):
            have[r["photo_id"]].append(tuple(r.values())[1:])
    changed = [r for r in targets if _key(want.get(r["photo_id"], [])) != _key(have.get(r["photo_id"], []))]
    mine = set(ids)                              # another photo of the burst that waits for the models: left as it is
    changed = [r for r in changed if r["photo_id"] in mine or not pipeline.needs_models(con.execute(
        pipeline.DET_SELECT + " WHERE d.photo_id = ?", (r["photo_id"],)).fetchall(), s)]
    if not changed:
        return 0
    vids = set()
    for part in _chunks([r["photo_id"] for r in changed], 500):
        q = ",".join("?" * len(part))
        vids |= {r["visit_id"] for r in db.at_once(con, "SELECT DISTINCT visit_id FROM sightings WHERE photo_id IN "
                                                   f"({q}) AND visit_id IS NOT NULL", part)}
        con.execute(f"DELETE FROM sightings WHERE photo_id IN ({q})", part)
    # the new sightings first, then each visit once: a long visit isn't rebuilt photo by photo
    props, seen, rows = set(), {}, []
    for r in changed:
        if want.get(r["photo_id"]):
            props.add(pipeline.write_sightings(con, r["photo_id"], db.parse_ts(r["ts"]), r["camera"], bool(r["ir"]),
                                               want[r["photo_id"]], s, seen, rows))
    pipeline.insert_rows(con, rows)
    pipeline.rebuild_visits(con, vids, props, s)
    return len(changed)


def _run_of(con, camera, ts: str, gap) -> list:
    """The done photos on this camera around ts, each no more than gap after the one before (a burst's photos, and
    more: photos without an animal don't end this run)."""
    t, span = db.parse_ts(ts), timedelta(minutes=30)
    while True:
        lo, hi = t - span, t + span
        rows = sorted(db.at_once(con, "SELECT photo_id, camera, ts, ir FROM photos WHERE status = 'done' AND " + db.TS_OK
                                 + " AND camera IS ? AND ts BETWEEN ? AND ?", (camera, lo.strftime(ISO), hi.strftime(ISO))),
                      key=lambda r: (r["ts"], r["photo_id"]))
        times = [db.parse_ts(r["ts"]) for r in rows]
        a = b = next((i for i, x in enumerate(times) if x == t), None)
        if a is None:
            return []
        while a > 0 and times[a] - times[a - 1] <= gap:
            a -= 1
        while b + 1 < len(times) and times[b + 1] - times[b] <= gap:
            b += 1
        if (times[a] - lo > gap and hi - times[b] > gap) or span > timedelta(days=2):
            return rows[a:b + 1]
        span *= 4                                # it reaches the edge of what was read


def _wanted(con, s: Settings, targets, contain) -> dict:
    """{photo id: sighting values} each target photo should have, from its stored boxes, with its burst's frames
    counted together (pipeline.fold_burst). Bursts are made of the target photos with animals (a recount around
    some photos spans hours on each side: a burst lasts seconds to minutes)."""
    raw, before = {}, {}                         # before: without the owner's fixes of one photo, which stay that photo's
    for part in _chunks([r["photo_id"] for r in targets], 500):
        q = ",".join("?" * len(part))
        dets = defaultdict(list)
        for r in sorted(db.at_once(con, pipeline.DET_SELECT + f" WHERE d.photo_id IN ({q})", part),
                        key=lambda r: r["det_id"]):
            dets[r["photo_id"]].append(r)
        for pid in part:
            raw[pid] = pipeline.sighting_values(pipeline.labeled_from_rows(dets.get(pid, []), s), contain)
        before.update(pipeline.values_before(con, dets, s, contain))
    want = dict(raw)
    gap = timedelta(seconds=pipeline.BURST_SECONDS)
    by_cam = defaultdict(list)
    for r in targets:
        if before.get(r["photo_id"], raw.get(r["photo_id"])):
            by_cam[r["camera"]].append((db.parse_ts(r["ts"]), r["photo_id"]))
    for frames in by_cam.values():
        frames.sort()
        burst, last = [], None
        for t, pid in frames + [(None, None)]:
            if t is None or (last is not None and t - last > gap):
                if len(burst) > 1:
                    want.update(pipeline.fold_burst([(p, raw[p]) for p in burst], before))
                burst = []
            if t is not None:
                burst.append(pid)
                last = t
    return want


def _recount_batch(con, s: Settings, part: list, requeue: bool, contain, stats: dict, wanted: dict | None = None):
    q = ",".join("?" * len(part))
    # read in one step each (db.at_once): beside a busy thread, row by row took a whole recount minutes. In the order of
    # their paths, always: it decides the visits' ids, and which of two equal photos of one second stands for a visit
    photos = {r["photo_id"]: r for r in sorted(db.at_once(
        # +status: found by photo_id; SQLite 3.40 (the image) would read every processed photo for each batch
        con, f"SELECT photo_id, camera, ts, ir, source_id, path FROM photos WHERE +status = 'done' AND {db.TS_OK} "
             f"AND photo_id IN ({q})", part), key=lambda r: (r["source_id"], r["path"]))}
    dets, have = defaultdict(list), defaultdict(list)
    for r in sorted(db.at_once(con, pipeline.DET_SELECT + f" WHERE d.photo_id IN ({q})", part), key=lambda r: r["det_id"]):
        dets[r["photo_id"]].append(r)
    for r in db.at_once(con, f"SELECT photo_id, label, count, confidence, score, id_source FROM sightings "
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
        pipeline.add_sightings(con, pid, db.parse_ts(p["ts"]), p["camera"], bool(p["ir"]), labeled, s,
                               contain)
    stats["changed"] += len(changed)


_key = pipeline.values_key
