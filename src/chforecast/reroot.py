"""Moving the photo source one folder up or down without processing the photos again.

Photos are stored by their path relative to the photo source's folder. When the source changes from a folder to
the folder inside it (or to the folder above it), every photo's path loses (or gains) one leading folder, and
the server would otherwise queue them all again as new photos. Instead, the stored paths are re-mapped in
place: a photo keeps its id, status, detections and sightings when the new folder has a file at the re-mapped
path with the same size (the same rule as bringing in results, merge.py, whose path mapping this reuses).

The camera of each photo follows the new paths (sources.camera_of): one folder per camera, date folders and
loose photos at the top are the top (sources.TOP, read as "main"). So cameras can split (a wrapper folder read as one camera becomes the cameras
inside it) or merge. Cameras on different properties never merge: a re-map that would put them into one camera is
refused before anything changes (a buddy's share key for one property could otherwise see the other's photos).
A new camera takes its settings (property, location, clock, note) from the camera most of its photos came from; it keeps that camera's name too when it's a plain rename (all of one camera's photos, and
only those). Cameras left without photos are removed. Sightings move with their photos, visits are rebuilt for
the properties involved, and a photo whose camera clock setting changed gets its time worked out again.

Share keys never see more than before: a key that listed cameras keeps the ones still there and gets a new
camera only when every camera its photos came from was on the key.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from . import astro, db, pipeline
from .merge import _mapper
from .sources import camera_name, camera_of, default_camera

ISO = pipeline.ISO
PROCESSED = ("done", "duplicate")


class RerootError(ValueError):
    pass


def plan(con, kind: str, prefix: str, listing: dict[str, int], sid: int = 1) -> dict:
    """Which stored photos of storage sid move to which path and camera. listing: the new folder's files, path ->
    size."""
    f = _mapper(kind, prefix)
    moves, stay = [], set()
    outside = unmatched = 0
    for r in con.execute("SELECT photo_id, path, size, status, camera FROM photos WHERE source_id = ? "
                         "ORDER BY photo_id", (sid,)):
        q = f(r["path"])
        if q is None:
            outside += 1
            stay.add(r["path"])
        elif listing.get(q) != r["size"]:
            unmatched += 1
            stay.add(r["path"])
        else:
            moves.append({"id": r["photo_id"], "path": q, "status": r["status"], "old": r["camera"],
                          "new": default_camera(camera_of(q))})
    clash = sum(1 for m in moves if m["path"] in stay)
    mixed = _mixed(con, moves)
    return {"moves": moves, "outside": outside, "unmatched": unmatched, "clash": clash, "mixed": mixed,
            "reason": _mixed_reason(mixed[0]) if mixed else None,
            "processed": sum(1 for m in moves if m["status"] in PROCESSED)}


def _mixed(con, moves) -> list[dict]:
    """The cameras the re-map would fill from cameras on more than one property: each with the cameras (the
    one already there, if any, and those its photos come from) and their properties."""
    cams = {r["camera"]: (r["name"], r["property_id"]) for r in con.execute("SELECT camera, name, property_id FROM cameras")}
    props = {r[0]: r[1] for r in con.execute("SELECT property_id, name FROM properties")}
    into = defaultdict(set)
    for m in moves:
        into[m["new"]].add(m["old"])
    out = []
    for new, olds in sorted(into.items()):
        parts = sorted({c for c in olds | {new} if c in cams}, key=lambda c: (cams[c][0] or c).lower())
        if len({cams[c][1] for c in parts}) > 1:
            out.append({"camera": new, "from": [{"camera": c, "name": cams[c][0] or camera_name(c),
                                                 "property": props.get(cams[c][1], "")} for c in parts]})
    return out


def _mixed_reason(m: dict) -> str:
    names = [f"'{c['name']}' ({c['property']})" for c in m["from"]]
    both = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return (f"Can't keep results: {both} would become one camera, and they belong to different properties. "
            "Put them in separate camera folders, or switch without keeping results.")


def summary(con, kind: str, prefix: str, listing: dict[str, int], sid: int = 1) -> dict:
    """The picker's preview of a re-map. Reads only."""
    p = plan(con, kind, prefix, listing, sid)
    return {"photos": len(p["moves"]), "processed": p["processed"], "not_found": p["unmatched"] + p["outside"],
            "clash": p["clash"], "mixed": p["mixed"], "reason": p["reason"]}


def apply(con, s, kind: str, prefix: str, listing: dict[str, int], sid: int = 1) -> dict:
    """Re-map the stored paths of storage sid, inside the caller's transaction. Raises RerootError when it can't
    be done."""
    p = plan(con, kind, prefix, listing, sid)
    if p["clash"]:
        raise RerootError(f"{p['clash']} photos would land on paths the server already has for other photos: "
                          "switch without re-mapping instead")
    if p["mixed"]:
        raise RerootError(p["reason"])
    moves = p["moves"]
    if not moves:
        return {"moved": 0, "processed": 0, "cameras_added": [], "cameras_removed": []}
    cams = {r["camera"]: dict(r) for r in con.execute("SELECT * FROM cameras")}
    feeders = defaultdict(Counter)                  # new camera -> old cameras its photos come from
    outflow = defaultdict(set)                      # old camera -> new cameras its photos go to
    for m in moves:
        feeders[m["new"]][m["old"]] += 1
        outflow[m["old"]].add(m["new"])
    moved_ids = {m["id"] for m in moves}
    left = Counter()                                # old camera -> its photos that don't move
    for r in con.execute("SELECT photo_id, camera FROM photos"):
        if r["photo_id"] not in moved_ids:
            left[r["camera"]] += 1

    # new cameras, with the settings of the camera most of their photos come from
    added = []
    now = db.now_local(s.zone)
    for new, fed in sorted(feeders.items()):
        if new in cams:
            continue
        main = cams.get(fed.most_common(1)[0][0])
        if main is None:
            pipeline.ensure_camera(con, new, s)
        else:
            rename = len(fed) == 1 and outflow[main["camera"]] == {new} and not left[main["camera"]]
            con.execute("INSERT INTO cameras (camera, property_id, lat, lon, name, note, clock, offset_hours, "
                        "created_at, name_set, facing, fov, range_m, view_group) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (new, main["property_id"], main["lat"], main["lon"], main["name"] if rename else camera_name(new),
                         main["note"] if rename else "", main["clock"], main["offset_hours"], now,
                         main["name_set"] if rename else 0, main["facing"], main["fov"], main["range_m"],
                         main["view_group"]))
        added.append(new)
    cams = {r["camera"]: dict(r) for r in con.execute("SELECT * FROM cameras")}
    old_props = {cams[o]["property_id"] for o in outflow if o in cams}

    # the paths: out of the way first, so a path another moving photo had is free
    con.executemany("UPDATE photos SET path = ? WHERE photo_id = ?", [(f"\0reroot/{m['id']}", m["id"]) for m in moves])
    con.executemany("UPDATE photos SET path = ?, camera = ? WHERE photo_id = ?",
                    [(m["path"], m["new"], m["id"]) for m in moves])
    con.executemany("UPDATE sightings SET camera = ? WHERE photo_id = ?", [(m["new"], m["id"]) for m in moves])
    # a photo now on a camera with another clock setting: its time as the worker would work it out
    for m in moves:
        a, b = cams.get(m["old"]), cams[m["new"]]
        if a is None or (a["clock"], a["offset_hours"]) == (b["clock"], b["offset_hours"]):
            continue
        r = con.execute("SELECT cam_time FROM photos WHERE photo_id = ?", (m["id"],)).fetchone()
        if db.usable_ts(r["cam_time"]):
            ts = astro.corrected_time(db.parse_ts(r["cam_time"]), b["clock"], b["offset_hours"],
                                      s.zone).strftime(ISO)
            con.execute("UPDATE photos SET ts = ?, ts_utc = NULL WHERE photo_id = ?", (ts, m["id"]))
            con.execute("UPDATE sightings SET ts = ? WHERE photo_id = ?", (ts, m["id"]))

    # cameras left empty go, unless an SD card is assigned to one that can't simply follow
    removed = []
    for old in sorted(outflow):
        if old in feeders or left[old] or old not in cams:
            continue
        if con.execute("SELECT 1 FROM card_cameras WHERE camera = ?", (old,)).fetchone():
            if len(outflow[old]) != 1:
                continue
            con.execute("UPDATE card_cameras SET camera = ? WHERE camera = ?", (next(iter(outflow[old])), old))
        if len(outflow[old]) == 1:                                  # what was logged about it goes along (events.py)
            con.execute("UPDATE refills SET camera = ? WHERE camera = ?", (next(iter(outflow[old])), old))
        con.execute("DELETE FROM cameras WHERE camera = ?", (old,))
        if cams[old]["is_default"] and len(outflow[old]) == 1:     # the same camera under its new folder
            con.execute("UPDATE cameras SET is_default = 1 WHERE camera = ?", (next(iter(outflow[old])),))
        removed.append(old)
    _share_keys(con, feeders, set(added), set(removed))
    con.execute("DELETE FROM folder_cameras WHERE source_id = ?", (sid,))   # another level now: cameras follow

    new_props = {cams[c]["property_id"] for c in feeders}
    pipeline.relight(con, s, list(feeders))
    for prop in sorted(old_props | new_props):
        pipeline.regroup_property(con, prop, s)
    con.execute("DELETE FROM forecasts WHERE selection != ''")     # keyed by camera ids: built again when asked
    db.set_meta(con, "counts_changed_at", now)
    return {"moved": len(moves), "processed": p["processed"], "cameras_added": added, "cameras_removed": removed}


def drop_queue(con, sid: int | None = None) -> dict:
    """A new photo source without re-mapping: the photos the old one queued but never processed are paths in the
    old folder, so the worker could only fail on each of them (and their camera stayed, empty). They go; the next
    poll queues whatever the new folder has. Processed photos keep their results, also the ones queued to be
    processed again (pipeline.requeue). Cameras left with no photos at all go too, unless an SD card is assigned to
    one. Only storage sid's photos, when given. Inside the caller's transaction."""
    where = ("status = 'queued' AND processed_at IS NULL AND photo_id NOT IN "   # queued again: keeps its results
             "(SELECT best_photo_id FROM visits WHERE best_photo_id IS NOT NULL)")
    if sid is not None:
        where += f" AND source_id = {int(sid)}"
    cams = {r[0] for r in con.execute(f"SELECT DISTINCT camera FROM photos WHERE {where}")}
    gone = con.execute(f"DELETE FROM photos WHERE {where}").rowcount
    removed = []
    for cam in sorted(c for c in cams if c is not None):
        if con.execute("SELECT 1 FROM photos WHERE camera = ? UNION ALL SELECT 1 FROM card_cameras WHERE camera = ?",
                       (cam, cam)).fetchone():
            continue
        con.execute("DELETE FROM cameras WHERE camera = ?", (cam,))
        removed.append(cam)
    if removed:
        _share_keys(con, {}, set(), set(removed))
    return {"dropped": gone, "cameras_removed": removed}


def _share_keys(con, feeders: dict, added: set, removed: set):
    """Camera lists on share keys follow the cameras, never widening what a key sees."""
    for r in con.execute("SELECT key_id, cameras FROM share_keys WHERE cameras IS NOT NULL").fetchall():
        try:
            had = json.loads(r["cameras"])
        except ValueError:
            continue
        now = [c for c in had if c not in removed]
        for new in sorted(added):
            if new not in now and set(feeders[new]) <= set(had):
                now.append(new)
        if now != had:
            con.execute("UPDATE share_keys SET cameras = ? WHERE key_id = ?", (json.dumps(now), r["key_id"]))
