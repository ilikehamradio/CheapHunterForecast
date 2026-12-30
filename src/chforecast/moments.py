"""The exact moment of each photo (photos.ts_utc), beside its local time (photos.ts).

Local time says when in the day it was, which is what the forecast and the screens go by. It can't say how far apart two photos
are on the night the clocks go back: 1:55 and then 1:02 are 7 minutes apart, not 53 minutes the wrong way round. So the gaps
between visits are measured in UTC (fcmodel.visit_runs, web.group_log).

A camera that never changes its clock (always_dst, always_std) stamps one exact moment. One that follows the clock change stamps that
hour twice: its photos in the order of their files show where the clock went back; where they don't, the first time through is taken.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import astro, db

ISO = "%Y-%m-%dT%H:%M:%S"
ZONE_META = "moments_zone"         # the time zone the stored moments were worked out in
BATCH = 5000


def utc(t: datetime, zone, fold: int = 0) -> datetime:
    """The moment of a local time, as a plain UTC time."""
    return t.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc).replace(tzinfo=None)


def twice(t: datetime, zone) -> bool:
    """Whether the clock shows t twice: the hour it's set back over."""
    return utc(t, zone) < utc(t, zone, 1)


def _second_time(rows) -> set[int]:
    """Of one camera's photos in one such hour, (id, stamp) in the order of their files: those from the second time through. The
    stamps jump back exactly once then; any other pattern (files not in order) says nothing."""
    back = [i for i in range(1, len(rows)) if rows[i][1] < rows[i - 1][1]]
    return {pid for pid, _ in rows[back[0]:]} if len(back) == 1 else set()


def fill(con, zone) -> int:
    """Work out the moments that are missing (a new photo, an older version's, one whose time was corrected: a trigger clears it).
    How many. In short transactions, so nothing waits for it."""
    if db.get_meta(con, ZONE_META) != str(zone):
        with con:
            con.execute("UPDATE photos SET ts_utc = NULL WHERE ts_utc IS NOT NULL")
            db.set_meta(con, ZONE_META, str(zone))
    rows = con.execute(f"SELECT photo_id, camera, path, cam_time, ts FROM photos WHERE ts_utc IS NULL AND status = 'done' AND {db.TS_OK} ORDER BY camera, path").fetchall()
    if not rows:
        return 0
    clocks = {r[0]: (r[1], r[2] or 0) for r in con.execute("SELECT camera, clock, offset_hours FROM cameras")}
    out, unsure = [], defaultdict(list)
    for r in rows:
        t = db.parse_ts(r["ts"])
        clock, off = clocks.get(r["camera"], ("local", 0))
        if not twice(t, zone):
            out.append((utc(t, zone), r["photo_id"], r["ts"]))
        elif clock != "local" and db.usable_ts(r["cam_time"]):
            out.append((astro.moment(db.parse_ts(r["cam_time"]), clock, zone) + timedelta(hours=off), r["photo_id"], r["ts"]))
        else:
            unsure[r["camera"], t.date()].append((r["photo_id"], t, r["ts"]))
    for (cam, day), some in unsure.items():
        if len(some) < 1000:      # with the ones already done, so a photo that comes later is seen beside them
            lo, hi = min(t for _, t, _ in some).replace(minute=0, second=0), max(t for _, t, _ in some).replace(minute=59, second=59)
            some = [(p, db.parse_ts(ts), ts) for p, ts in con.execute(f"SELECT photo_id, ts FROM photos WHERE camera = ? AND status = 'done' AND {db.TS_OK} AND ts BETWEEN ? AND ? ORDER BY path",
                                                                   (cam, lo.strftime(ISO), hi.strftime(ISO)))]
        late = _second_time([(p, t) for p, t, _ in some])
        out += [(utc(t, zone, int(p in late)), p, ts) for p, t, ts in some]
    # only where its time is still the one read above: a correction made meanwhile waits for the next round
    for i in range(0, len(out), BATCH):
        with con:
            con.executemany("UPDATE photos SET ts_utc = ? WHERE photo_id = ? AND ts = ?", [(t.strftime(ISO), p, ts) for t, p, ts in out[i:i + BATCH]])
    return len(out)
